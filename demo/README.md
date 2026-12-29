The bundled test video is a 5-second synthetic FFmpeg test pattern, not
third-party media. Recreate it with:

ffmpeg -f lavfi -i testsrc2=size=640x360:rate=24 -t 5 -c:v libx264 -pix_fmt yuv420p traceory-demo-input.mp4
