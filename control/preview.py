"""Incremental, registered JPEG preview. Original RAW files are independent."""
from pathlib import Path
import os
import time

import astroalign
import cv2
import numpy as np
import sep
from PIL import Image, ImageOps

cv2.setNumThreads(2)


class PreviewStack:
    def __init__(self, output, max_edge=1280):
        self.output = Path(output)
        self.max_edge = max_edge
        self.reference = None
        self.total = self.coverage = None
        self.count = 0
        self.white = None

    def add(self, path):
        with Image.open(path) as source:
            image = ImageOps.exif_transpose(source).convert('RGB')
            image.thumbnail((self.max_edge, self.max_edge), Image.Resampling.LANCZOS)
            rgb = np.asarray(image).astype(np.float32) / 255
        # Approximate sRGB inversion for averaging; this is a JPEG viewing aid,
        # not a calibrated RAW or photometry product.
        rgb = np.where(rgb <= .04045, rgb / 12.92, ((rgb + .055) / 1.055) ** 2.4)
        gray = np.ascontiguousarray(rgb.mean(axis=2))
        bg = sep.Background(gray, bw=48, bh=48)
        # JPEG quantisation can yield exactly flat background tiles; a floor
        # prevents zero-error tiles from swallowing stars into huge detections.
        stars = sep.extract(gray - bg.back(), 5, err=np.maximum(bg.rms(), .0001), minarea=3)
        stars = stars[(stars['b'] > .45) & (stars['a'] / stars['b'] < 3)]
        stars = stars[np.argsort(stars['flux'])[::-1]][:100]
        points = np.column_stack((stars['x'], stars['y']))
        if len(points) < 10:
            raise ValueError('For få tydelige stjerner til hurtig stak')
        h, w = gray.shape
        if self.reference is None:
            self.reference = points
            self.total = np.zeros_like(rgb)
            self.coverage = np.zeros((h, w), np.float32)
            matrix = np.eye(2, 3)
            error = 0.
        else:
            if rgb.shape != self.total.shape:
                raise ValueError('Billedformatet har ændret sig')
            transform, pairs = astroalign.find_transform(points, self.reference, max_control_points=60)
            error = float(np.sqrt(np.mean(np.sum((transform(pairs[0])-pairs[1])**2, axis=1))))
            if len(pairs[0]) < 10 or error > 2 or not .97 < transform.scale < 1.03:
                raise ValueError('Stjernerne kunne ikke justeres sikkert')
            matrix = transform.params[:2]
        aligned = cv2.warpAffine(rgb, matrix, (w, h))
        mask = cv2.warpAffine(np.ones((h, w), np.float32), matrix, (w, h))
        self.total += aligned
        self.coverage += mask
        self.count += 1
        mean = self.total / np.maximum(self.coverage[..., None], 1e-6)
        residual = mean.copy()
        for c in range(3):
            background = sep.Background(np.ascontiguousarray(mean[..., c]), bw=64, bh=64)
            residual[..., c] -= background.back()
        if self.white is None:
            self.white = max(.015, float(np.percentile(np.maximum(residual.mean(axis=2), 0), 99.9)) * 4)
        display = np.arcsinh(np.maximum(residual + .0001, 0) * (5/self.white)) / np.arcsinh(5)
        rendered = Image.fromarray(np.uint8(np.clip(display, 0, 1) * 255))
        temporary = self.output.with_suffix('.tmp')
        rendered.save(temporary, format='JPEG', quality=93)
        # A Windows viewer may briefly hold the previous preview open. Retrying
        # publication is safe; unlike shutter commands, it has no camera effect.
        for attempt in range(8):
            try:
                os.replace(temporary, self.output)
                break
            except PermissionError:
                if attempt==7:
                    raise
                time.sleep(.025)
        return {'accepted':self.count, 'stars':len(points), 'alignment_rms_px':round(error, 3),
                'kind':'registered JPEG preview; RAW originals preserved'}
