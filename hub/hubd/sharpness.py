"""Focus help for the cameras view: how sharp the middle of a still is.

OpenCV is imported on first use, so hubd starts without it (and its memory) until a still
is measured.
"""
_cv = None


def _cv2():
    global _cv
    if _cv is None:
        import cv2
        import numpy
        # One thread: reading one still doesn't need more, and OpenCV's thread pool (on top
        # of hubd's request threads) made glibc keep hundreds of MB it had freed (2026-11-16).
        cv2.setNumThreads(1)
        _cv = (cv2, numpy)
    return _cv


def sharpness(jpeg, crop=1 / 3):
    """Detail in the middle of the picture (variance of the Laplacian on the central third, full resolution).

    Higher is sharper; only comparable for one camera looking at the same scene.
    """
    cv2, np = _cv2()
    im = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_GRAYSCALE)
    if im is None:
        raise ValueError("not an image")
    h, w = im.shape
    ch, cw = int(h * crop), int(w * crop)
    c = im[(h - ch) // 2:(h + ch) // 2, (w - cw) // 2:(w + cw) // 2]
    return round(float(cv2.Laplacian(c, cv2.CV_64F).var()), 1)
