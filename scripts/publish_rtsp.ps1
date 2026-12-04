# Publishes a looping MP4 to MediaMTX as rtsp://127.0.0.1:8554/traffic  (Phase 1 of the case study)
param([string]$Video = "D:\VehicleDetection\videos\traffic.mp4")
$ffmpeg = "C:\Users\punam\Downloads\ffmpeg-9.1-essentials_build\ffmpeg-9.1-essentials_build\bin\ffmpeg.exe"
& $ffmpeg -re -stream_loop -1 -i $Video -vf "scale=1280:-2" -c:v libx264 -preset ultrafast -tune zerolatency -pix_fmt yuv420p -an -f rtsp -rtsp_transport tcp "rtsp://127.0.0.1:8554/traffic"
