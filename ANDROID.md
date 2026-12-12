# RiceHub on phones

## What works today (nothing to build)
- **Install from the browser**: Android Chrome shows "Install the RiceHub app"; iPhone Safari: Share -> Add to Home Screen. It opens full screen with its own icon and home-screen shortcuts (Search, My orders, Sell).
- **Push alerts** (new order, shipped, delivered, refund, messages) work on Android Chrome/Edge/Firefox and on iPhone (iOS 16.4+) once the app is added to the Home Screen. The person turns it on in Account -> Alerts or from the banner on My orders. No Firebase account is needed.
- Set `RICEHUB_PUSH_CONTACT=mailto:you@yourdomain.com` (Apple and others want a real contact).

## The Play Store app (about 20 minutes, on your computer)
This is a real Android app that opens your site full screen (a Trusted Web Activity). It cannot be built in the cloud sandbox I work in (it needs Java, the Android SDK and the internet), so the project is prepared and you run one script.
1. Deploy RiceHub on HTTPS at your domain (see README).
2. Install Node 18+ and Java 17+, then: `cd android && ./build.sh ricehub.yourdomain.com in.yourname.ricehub`
   (pick your own package id; it can never change after you publish). The first run asks you to create a signing key. **Back up the key file and its password. Without them you can never update the app.**
3. It writes `build/app-release-bundle.aab` (for Google Play) and `build/app-release-signed.apk` (install it on a phone to test first).
4. Run `npx @bubblewrap/cli fingerprint list`, and on your server set `RICEHUB_ANDROID_SHA256=<that fingerprint>` and `RICEHUB_ANDROID_PACKAGE=<your package id>`. Check `https://yourdomain/.well-known/assetlinks.json` shows it. Now the browser bar disappears inside the app.
5. Google Play Console (one-time US$25): create the app, upload the `.aab`, add screenshots, a privacy policy URL and the "Data safety" form, then submit.
Push alerts keep working inside this app because it uses Chrome's push.

## iPhone App Store
Apple does not accept a plain web wrapper. The home-screen install above is the supported route. A real iOS app means building one in Swift or Flutter against `API.md`.

## If you later need a fully native app
Use `API.md` (same backend, Bearer token). Reasons to do this: scanning barcodes, deep offline use, Play-Store-only features. Most marketplaces do not need it at the start.

## Updates

The Android app is a Trusted Web Activity: it shows your live website. A normal site deploy updates every installed app, with the in-app "Update" banner. You only upload a new app version to Play when you change the package name, icon, app name or signing key.
