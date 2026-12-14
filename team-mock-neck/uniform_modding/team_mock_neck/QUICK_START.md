# SMB4 Team Mock Neck

1. Extract the ZIP and double-click **SMB4 Team Mock Neck.cmd**. The download includes its Windows runtime.
2. Check **SMB4 installation** points to your Steam game folder. Use **Browse** for another library. This build supports Windows Steam build `17068112`.
3. The team list starts in **Playable saves**. The **Game mode** column shows Season, Franchise, or Elimination. Use **Show** to pick one save, or switch to **Customization teams** to style a source team. Find and select a team. Pick **This copy** for the selected save or **Linked copies** for the team and its saved relatives. Choose a fabric color and an optional transparent PNG, then click **Save style**. Use Ctrl or Shift to give several selected entries the same style.
4. Close SMB4 and click **Apply styles**. The editor backs up the current character index and DirectInput DLL, then installs into your regular Steam game folder. If Windows denies access to the folder, reopen the editor as administrator.
5. Set Steam to Offline Mode and click **Launch offline**. When the editor confirms **Team Mock Neck is running**, open **Player Editor → Body** and turn **Mock Neck** on for a player. Select another player and switch back to refresh the preview.

To revert, close SMB4 and click **Disable**. This restores the previous index and DLL. The editor keeps your styles, PNGs, and player toggles in `%LOCALAPPDATA%\SMB4 Team Mock Neck`. If you tested in the earlier separate copy, Apply brings over its player toggles the first time.

Team GUIDs and saved source links determine which style applies. An assignment for **This copy** takes precedence over a linked style. Imported teams without a saved link can share a style by selecting their entries together. Teams without an assignment use their stock appearance.

The color box shows the chosen fabric color and PNG. In-game lighting affects apparent brightness. The game log for this variant is `%TEMP%\SMB4-Team-Mock-Neck.log`.

## License

Team Mock Neck is available under the [MIT License](LICENSE). The bundled runtime has its own license notices in the `runtime` folder.
