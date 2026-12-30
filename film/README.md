# The opening film

The video on the first page is rendered in Blender (Cycles) from a layout the app planned itself for
the generated sample land (`plan.json`). It contains no real survey data.

You do not need any of this to run the app. The finished video is already in `web/public`.

## Make it again

Needs Blender 4.5, ffmpeg and about 600 MB of free space. An NVIDIA card renders it in a few hours;
without one it uses the processor and takes far longer.

```
python get_assets.py
blender -b --factory-startup -P render.py -- assets plan.json stills layout 32 960
blender -b --factory-startup -P render.py -- assets plan.json frames film 64 2560
```

The first Blender line renders one test picture. The second renders all 576 frames and skips the ones
already there, so it can be stopped and started again.

## Turn the frames into video

```
ffmpeg -framerate 24 -i frames/%04d.jpg -vf "fade=t=in:st=0:d=0.5:color=0x101210,fade=t=out:st=23.3:d=0.7:color=0x101210,scale=2560:-2:flags=lanczos:in_range=full:out_range=limited:out_color_matrix=bt709,format=yuv420p" -color_range tv -colorspace bt709 -color_primaries bt709 -color_trc bt709 -c:v libx264 -preset slow -tune film -crf 22 -movflags +faststart -an ../web/public/intro-2k.mp4
```

For `intro.mp4` (1080p) use `scale=1920:-2`, `-crf 21` and the same other settings.

## Credits

Textures, skies and tree models: [Poly Haven](https://polyhaven.com), CC0.
