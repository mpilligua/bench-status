#!/usr/bin/env python3
"""Background-region PSNR for the background-only runs, train and held-out.

This is the metric behind the `psnr` and `train_psnr` fields of bg.json.

Definition
----------
  region   shadowDDRN mask == 0, i.e. everything except vehicles, their 10 px
           ring and their dynamic shadows. That is exactly the region those
           models were trained on, so nothing outside the loss is scored.
  score    pooled MSE over the whole split, not a mean of per-frame PSNR:
               PSNR = 10 * log10(N / sum((pred - gt)**2))
           with images in [0, 1] and N = (pixels in region) * 3. Pooling is
           what makes train and held-out comparable within a row; do not mix
           it with a per-frame mean.
  splits   held-out = f % 4 == 0 and f > 0, train = every other frame, which
           matches bench_site/collect.py.

Two input routes
----------------
  --renders   a directory of rendered frames, full resolution. Use this.
  --video     a bgcmp-style mosaic to read a panel out of. Only for when the
              renders are gone. The 640 px panels read about +1.55 dB high
              against the same frames at native resolution (measured on
              b_wy1738 AD-GS), so numbers from the two routes are NOT
              comparable with each other.

The values currently in bg.json for "AD-GS (old preprocessing)" and "IDSplat"
came from the --video route, offset included. Scoring a new run with --renders
and putting it in the same table will show that 1.55 dB as if it were a result.
Either rescore the old runs from their renders, or say which route each column
used.

Usage
-----
  python bg_region_psnr.py --scene b_wy1738 \
      --renders /path/to/output/<scene>/test/ours_60000/renders \
      --gt      /path/to/waymo_rebuild/b_wy1738/image \
      --masks   /path/to/waymo_b_wy1738_bg_shadowDDRN.npz
"""
import argparse, json, os, re, subprocess, sys

import numpy as np
from PIL import Image


def load_rgb(path, size=None):
    im = Image.open(path).convert("RGB")
    if size and im.size != size:
        im = im.resize(size, Image.BILINEAR)
    return np.asarray(im, np.float64) / 255.0


def frame_index(name):
    m = re.search(r"(\d+)", os.path.basename(name))
    return int(m.group(1)) if m else None


def video_frames(path, panel, panels):
    """yield (index, rgb) for one panel of a mosaic video"""
    ff = os.environ.get("FFMPEG", "ffmpeg")
    fp = os.environ.get("FFPROBE", "ffprobe")
    out = subprocess.run([fp, "-v", "error", "-select_streams", "v:0", "-show_entries",
                          "stream=width,height", "-of", "json", path],
                         capture_output=True, text=True, check=True).stdout
    s = json.loads(out)["streams"][0]
    W, H = int(s["width"]), int(s["height"])
    pw = W // panels
    p = subprocess.Popen([ff, "-v", "error", "-i", path, "-f", "rawvideo",
                          "-pix_fmt", "rgb24", "-"], stdout=subprocess.PIPE)
    n, i = W * H * 3, 0
    while True:
        b = p.stdout.read(n)
        if len(b) < n:
            break
        fr = np.frombuffer(b, np.uint8).reshape(H, W, 3)
        yield i, fr[:, panel * pw:(panel + 1) * pw].astype(np.float64) / 255.0
        i += 1
    p.stdout.close(); p.wait()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scene", required=True)
    ap.add_argument("--masks", required=True, help="waymo_<scene>_bg_shadowDDRN.npz")
    ap.add_argument("--renders", help="directory of rendered frames (preferred)")
    ap.add_argument("--gt", help="directory of ground-truth frames; required with --renders")
    ap.add_argument("--video", help="mosaic video, as a fallback")
    ap.add_argument("--panel", type=int, default=1, help="panel index in the mosaic")
    ap.add_argument("--panels", type=int, default=3, help="panels in the mosaic")
    ap.add_argument("--label-rows", type=int, default=0,
                    help="top rows to drop, for videos with burnt-in captions")
    ap.add_argument("--out", help="write the result as JSON here")
    a = ap.parse_args()

    if not a.renders and not a.video:
        sys.exit("give --renders (with --gt) or --video")
    if a.renders and not a.gt:
        sys.exit("--renders needs --gt")

    masks = np.load(a.masks)["masks"]
    acc = {sp: {r: [0.0, 0] for r in ("bg", "full")} for sp in ("train", "held")}

    def add(f, pred, gt):
        if f >= len(masks):
            return
        h, w = pred.shape[:2]
        m = masks[f] == 0
        if m.shape != (h, w):
            m = np.asarray(Image.fromarray(m.astype(np.uint8) * 255)
                           .resize((w, h), Image.NEAREST)) > 127
        keep = np.ones((h, w), bool)
        if a.label_rows:
            keep[:a.label_rows, :] = False
        se = (pred - gt) ** 2
        sp = "held" if (f % 4 == 0 and f > 0) else "train"
        for r, sel in (("bg", keep & m), ("full", keep)):
            if sel.sum():
                acc[sp][r][0] += float(se[sel].sum())
                acc[sp][r][1] += int(sel.sum()) * 3

    if a.renders:
        gts = {frame_index(p): os.path.join(a.gt, p) for p in sorted(os.listdir(a.gt))
               if p.lower().endswith((".jpg", ".png"))}
        for p in sorted(os.listdir(a.renders)):
            if not p.lower().endswith((".jpg", ".png")):
                continue
            f = frame_index(p)
            if f is None or f not in gts:
                continue
            pred = load_rgb(os.path.join(a.renders, p))
            gt = load_rgb(gts[f], (pred.shape[1], pred.shape[0]))
            add(f, pred, gt)
    else:
        gt_panel = {}
        for i, img in video_frames(a.video, 0, a.panels):
            gt_panel[i] = img
        for i, img in video_frames(a.video, a.panel, a.panels):
            if i in gt_panel:
                add(i, img, gt_panel[i])

    res = {}
    for sp in ("train", "held"):
        for r in ("bg", "full"):
            s, n = acc[sp][r]
            res[f"{sp}_{r}"] = round(float(10 * np.log10(n / s)), 3) if n and s > 0 else None
    res["scene"] = a.scene
    res["route"] = "renders" if a.renders else "video"
    print(json.dumps(res, indent=1))
    if a.out:
        json.dump(res, open(a.out, "w"), indent=1)


if __name__ == "__main__":
    main()
