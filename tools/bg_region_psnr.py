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
              renders are gone, and only for held-out.

The --video route has two regimes, measured against native renders of the same
four AD-GS runs (pa102, ts3f54, tsea5f, wy6324):

  below ~30 dB   reads 0.0 to +1.6 dB high. The 640 px panels average away some
                 of the error. Usable, and the bias is bounded.
  above ~32 dB   reads low and increasingly so: -1.2 dB at a true 32.3, -1.7 at
                 35.0, -4.2 at 37.5. JPEG and H.264 cannot carry an error that
                 small, so what comes back is the codec, not the model. The
                 implied noise floor is 35-38 dB, matching a direct measurement
                 of 37.74 dB on b_wy1738.

So it is not a fixed offset and must not be corrected with one. Background
held-out scores sit at 19-29 dB and survive the video; background train scores
sit at 29-37 dB and do not. Score train from renders or leave it out.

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
    ap.add_argument("--cameras", help="cameras.npz, to map renders numbered per split "
                                      "(AD-GS render.py) onto real frame numbers via is_val_list")
    ap.add_argument("--split", choices=("test", "train"),
                    help="which split --renders holds; required with --cameras")
    ap.add_argument("--frame-numbers-are-real", action="store_true",
                    help="override the per-split numbering guard")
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
        rend = [p for p in sorted(os.listdir(a.renders))
                if p.lower().endswith((".jpg", ".png"))]

        # AD-GS render.py numbers its output 00000.png.. within each split, so the
        # name is a position in the split and not a frame. Taking it for a frame
        # silently scores every render against the wrong mask.
        if a.cameras:
            if not a.split:
                sys.exit("--cameras needs --split")
            isval = np.asarray(np.load(a.cameras)["is_val_list"]).astype(bool)
            want = [f for f in range(len(isval)) if (isval[f] if a.split == "test" else not isval[f])]
            if len(want) != len(rend):
                sys.exit(f"{len(rend)} renders but {len(want)} {a.split} frames in {a.cameras}; "
                         "wrong split or an incomplete render directory")
            order = want
        else:
            idx = [frame_index(p) for p in rend]
            looks_per_split = (sorted(i for i in idx if i is not None) == list(range(len(rend)))
                               and len(rend) < len(masks))
            if looks_per_split and not a.frame_numbers_are_real:
                sys.exit(f"{len(rend)} renders numbered 0..{len(rend)-1} against {len(masks)} frames: "
                         "these look numbered per split, not by frame. Pass --cameras cameras.npz "
                         "--split test|train to map them, or --frame-numbers-are-real if the names "
                         "really are frame numbers.")
            order = idx

        for p, f in zip(rend, order):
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
