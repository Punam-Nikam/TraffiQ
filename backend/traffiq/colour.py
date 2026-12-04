"""
Secondary classification stage: estimate vehicle colour from the cropped bounding box.

How it works (HSV = Hue, Saturation, Value):
  * Hue  = the "pure colour" (red, green, blue ...)
  * Sat  = how colourful (low = grey/white/black)
  * Value= brightness (low = black)
We look at the CENTRE of the crop (body panels, avoids road/background at edges),
label every pixel, and the most common label wins.
This is an ESTIMATE; it is affected by lighting, shadows and glare.
"""
import cv2
import numpy as np

LABELS = ["black", "white", "grey", "red", "orange", "yellow", "green", "blue", "purple"]


def estimate_colour(crop) -> str:
    if crop is None or crop.size == 0:
        return "unknown"
    h, w = crop.shape[:2]
    roi = crop[int(h * 0.25):int(h * 0.80), int(w * 0.20):int(w * 0.80)]
    if roi.size == 0:
        roi = crop
    roi = cv2.resize(roi, (40, 40))
    hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV).reshape(-1, 3).astype(int)
    H, S, V = hsv[:, 0], hsv[:, 1], hsv[:, 2]   # OpenCV hue range is 0-179

    black = V < 55
    white = (S < 40) & (V > 180) & ~black
    grey = (S < 55) & ~black & ~white
    chroma = ~(black | white | grey)
    scores = {
        "black": black.sum(),
        "white": white.sum(),
        "grey": grey.sum(),
        "red": (chroma & ((H < 8) | (H >= 170))).sum(),
        "orange": (chroma & (H >= 8) & (H < 20)).sum(),
        "yellow": (chroma & (H >= 20) & (H < 35)).sum(),
        "green": (chroma & (H >= 35) & (H < 85)).sum(),
        "blue": (chroma & (H >= 85) & (H < 130)).sum(),
        "purple": (chroma & (H >= 130) & (H < 170)).sum(),
    }
    return max(scores, key=scores.get)
