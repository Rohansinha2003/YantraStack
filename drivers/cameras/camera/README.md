# Ordinary cameras

The driver `camera` reads one camera that the operating system knows: the one in a laptop, or one on USB. It was tested with painted pictures, never with a camera.

```bash
yantra discover                                                   # lists cameras without switching one on
yantra devices add camera-1 --driver camera                       # the first camera
yantra devices add camera-2 --driver camera --set port=/dev/video2
yantra see camera-1 --save picture.jpg
```

In Studio, cameras appear under **Devices** by themselves. After **Add**, the tab **Camera** shows the picture.

## Good to know

- **It is switched on only while somebody looks**, for a moment when it connects, and for 8 seconds after the last picture. The light of most cameras shows it. An application needs the permission `devices.read` to take pictures.
- **On a Mac, you are asked once** whether the program that started YantraStack may use the camera, for example Terminal. If you said no, change it under System Settings, Privacy & Security, Camera, and connect again.
- **On Linux, the user of the runtime needs the group `video`.** A camera that is not on USB is not listed, and works with its path, if it delivers pictures through Video4Linux. The ribbon cameras of the Raspberry Pi 5 do not; they need a driver of their own.
- **It measures nothing.** It has no depth, and nobody has measured where it stands. So nothing can be located in its pictures, and an arm cannot be told to fetch what it shows.
- **Two cameras can change places** after a restart on Linux, because the system numbers them as it finds them. Use a path below `/dev/v4l/by-id/` then.
- It chooses the picture size that comes closest to `width` and `height`. A picture may be smaller than an application asked for, and is never stretched.
