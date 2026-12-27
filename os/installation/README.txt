YantraStack

First start with a screen and a keyboard: connect them and answer the questions.

First start without a screen: copy yantra-setup.example.json to yantra-setup.json, write your own values into it, and
put it here on this partition or on a USB stick (FAT). Then start the computer. "network" is only needed for Wi-Fi or
for a fixed address, and "ssh_keys" is optional. The file is deleted after it was used, because it holds your
password. If something in it is wrong, the reason is written to yantra-setup-error.txt next to it.

After a minute or two, open https://NAME.local in a browser on the same network, with the name from the file. The
browser warns about the certificate, because this computer made it itself. The screen of this computer shows its
fingerprint, so that you can compare.

If the computer does not start properly any more, create an empty file called yantra-recovery here. The next start
then opens a menu on the screen with ways to repair it.
