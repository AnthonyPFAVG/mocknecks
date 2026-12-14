# SMB4 Team Mock Neck

Pick a collar color and optional logo for a team, then choose which players wear it. You’ll need Windows and Super Mega Baseball 4 installed through Steam. This version supports Steam build `17068112`.

## 1. Download and open the editor

1. Open the GitHub repo while signed in. If you received a private repo invitation, accept it first.
2. Click the green **Code** button, then **Download ZIP**.
3. In File Explorer, right-click the downloaded ZIP and choose **Extract All**.
4. Open the extracted folder, then open **team-mock-neck**. Double-click **SMB4 Team Mock Neck.cmd**. Windows may show the name without `.cmd`.

If the game folder at the top of the editor is wrong, click **Browse** and select the folder containing `supermegabaseball.exe`.

## 2. Make a collar for one team

1. Under **Show**, pick the save you plan to open. Search for your team and click its row.
2. **This copy** applies the style only to the exact team on the one save that you selected. **Linked copies** applies the style to related copies of that team across saves.
3. Click **Choose color** and pick a color. For a logo, click **Choose PNG** and select an image file ending in `.png`. I recommend using a tightly cropped .png so that your image appears large. Leave the image blank for a plain collar.
4. Click **Save style**. Close SMB4 if it’s open, then click **Apply styles** and wait for **Styles applied**. This has to apply to all 44 player heads, so it will take a second. Check your progress in the bottom left.

## 3. Turn it on for a player

1. In Steam, choose **Steam → Go Offline**. Then click **Play** for SMB4. [Steam Offline Mode help](https://help.steampowered.com/en/faqs/view/0E18-319B-E34B-B2C8)
2. Open the same save and team you selected in the editor. Open a player in **Player Editor** and go to **Body**.
3. Set **Mock Neck** to **On**. Select a different player, then switch back to see the collar. This is a bit jank, but it's how to see the visual change.

Repeat step 3 for each player you want to wear it.

## Change or remove a collar

- **Change the design.** Close SMB4, edit the style, then click **Save style** and **Apply styles** again.
- **Remove it from one player.** In that player’s **Body** tab, set **Mock Neck** to **Off**.
- **Turn off the whole mod.** Close SMB4 and click **Disable** in the desktop editor to restore the previous game files.

[Source code](uniform_modding/team_mock_neck) · [Build instructions](BUILD.md) · [File checksums](SHA256SUMS.txt)

## License

Team Mock Neck is available under the [MIT License](LICENSE). The bundled runtime has its own license notices in the `runtime` folder.
