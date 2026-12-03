# Install on a Mac (without a developer account)

The app is not signed with an Apple Developer ID yet, so macOS blocks it the first time. This is expected for an
unsigned app and is safe to bypass once, if you trust where you got it.

## Requirements
- A Mac with Apple Silicon (M1 or later). The build is arm64 only.
- Tableau Desktop, to open the generated `.twb` workbooks. The app itself does not need Tableau to build them.

## Steps
1. Unzip `Tableau Design Builder.zip` and move `Tableau Design Builder.app` to your Applications folder.
2. Double-click the app. macOS shows "cannot be opened because the developer cannot be verified". Click **Done**.
3. Open **System Settings > Privacy & Security**, scroll to the security section and click **Open Anyway** next to
   "Tableau Design Builder". Confirm with your password.
4. Open the app again and click **Open**.

Alternative for step 3, in Terminal (only if you are comfortable with it):

```bash
xattr -dr com.apple.quarantine "/Applications/Tableau Design Builder.app"
```

## Your data
The app runs on your Mac, and files you drop in stay local. Nothing is uploaded, except that the reference library
may fetch the public title of a web page you add. Where results are written for the packaged app is an open issue
(see `docs/PACKAGING.md`): until it is fixed, do not rely on the location.

## Known limits
- Not notarized: each new download shows the warning once.
- Intel Macs are not supported by this build.
- Windows is not covered by this build.
