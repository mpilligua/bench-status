#!/usr/bin/env python3
"""Background-region PSNR at two scales: native resolution and the web-video scale.

Same region and pooling as bg_region_psnr.py (shadowDDRN mask == 0, pooled MSE over
the split, held-out = f % 4 == 0 and f > 0). The video scale is the panel size of the
bgcmp / bgdyn comparison videos: width 640, height = int(H * 640 / W) rounded down to
even. Render and GT are both resized there (bicubic, like ffmpeg's default scaler)
and the mask with nearest, so this isolates the resolution effect without the codec.

Usage
-----
  # renders named by real frame number (frame_000004.png, 000004.png, ...)
  python bg_scale_psnr.py --scene b_wy1738 --gt <waymo_rebuild>/b_wy1738/image \
      --masks waymo_b_wy1738_bg_shadowDDRN.npz --renders-frames <dir> --out res.json
  # AD-GS render.py output, numbered per split; split order from cameras.npz is_val_list
  python bg_scale_psnr.py ... --renders-test <run>/test/ours_60000/renders \
      --renders-train <run>/train/ours_60000/renders --cameras <waymo_rebuild>/b_wy1738/cameras.npz
"""
import argparse, json, os, re, sys

import numpy as np
from PIL import Image

PANEL_W = 640


def video_size(w, h):
    return PANEL_W, int(h * PANEL_W / w) // 2 * 2


def num(p):
    m = re.findall(r"\d+", os.path.basename(p))
    return int(m[-1]) if m else None


def imgs(d):
    return sorted(p for p in os.listdir(d) if p.lower().endswith((".png", ".jpg")))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scene", required=True)
    ap.add_argument("--gt", required=True)
    ap.add_argument("--masks", required=True)
    ap.add_argument("--renders-frames")
    ap.add_argument("--renders-test")
    ap.add_argument("--renders-train")
    ap.add_argument("--cameras")
    ap.add_argument("--out")
    a = ap.parse_args()

    masks = np.load(a.masks)["masks"]
    gts = {num(p): os.path.join(a.gt, p) for p in imgs(a.gt)}
    n = len(gts)
    assert sorted(gts) == list(range(n)) and len(masks) == n, (len(gts), len(masks))

    fr = {}
    if a.renders_frames:
        for p in imgs(a.renders_frames):
            fr[num(p)] = os.path.join(a.renders_frames, p)
    else:
        isval = np.load(a.cameras, allow_pickle=True)["is_val_list"].astype(bool)
        for d, want in ((a.renders_test, [f for f in range(n) if isval[f]]),
                        (a.renders_train, [f for f in range(n) if not isval[f]])):
            if not d:
                continue
            r = imgs(d)
            if len(r) != len(want):
                sys.exit(f"{d}: {len(r)} renders for {len(want)} frames")
            fr.update({f: os.path.join(d, p) for f, p in zip(want, r)})

    acc = {f"{sp}_{sc}": [0.0, 0] for sp in ("held", "train") for sc in ("native", "video")}
    for f in range(n):
        if f not in fr:
            continue
        sp = "held" if (f % 4 == 0 and f > 0) else "train"
        g = Image.open(gts[f]).convert("RGB")
        p = Image.open(fr[f]).convert("RGB")
        if p.size != g.size:
            p = p.resize(g.size, Image.BICUBIC)
        m = Image.fromarray((masks[f] == 0).astype(np.uint8) * 255)
        assert m.size == g.size, (m.size, g.size)
        vs = video_size(*g.size)
        for sc, (gi, pi, mi) in (("native", (g, p, m)),
                                 ("video", (g.resize(vs, Image.BICUBIC), p.resize(vs, Image.BICUBIC),
                                            m.resize(vs, Image.NEAREST)))):
            ga = np.asarray(gi, np.float64) / 255.0
            pa = np.asarray(pi, np.float64) / 255.0
            sel = np.asarray(mi) > 127
            acc[f"{sp}_{sc}"][0] += float(((pa - ga) ** 2)[sel].sum())
            acc[f"{sp}_{sc}"][1] += int(sel.sum()) * 3

    res = {k: (round(float(10 * np.log10(c / e)), 3) if c and e > 0 else None) for k, (e, c) in acc.items()}
    res.update(scene=a.scene, frames=len(fr), video_size=list(video_size(*Image.open(gts[0]).size)))
    print(json.dumps(res))
    if a.out:
        json.dump(res, open(a.out, "w"), indent=1)


if __name__ == "__main__":
    main()
