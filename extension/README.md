# Candy Snatcher extension

For Chrome and Edge. Sends the video on the page in front of you, and what you saved on Facebook and Instagram, to the app on this PC.

The app keeps a ready copy of this folder and shows how to add it: Settings → Browser extension. After an update of the app, the extension reloads itself from there.

## Files
- `rank.js`: decides which video is the real one and which are ads
- `finder.js`: looks at the videos in a page, only when asked
- `media.js`: notes the streams a page loads, snatches, lends logins for sites you turned on
- `link.js`: the open line to the app, so its window can start checks and imports
- `posts.js`, `pictures.js`: open your saved Facebook posts one by one, when you press "Save pictures" in the app, and read the addresses of their pictures. The only thing they press is "next photo"
- `parse.js`, `reader.js`: read your Facebook Saved page. They only scroll, open your own collections and press "See more" under them
- `insta.js`: reads your Instagram Saved page (with `reader.js`) and what is in a saved post. Only when you press a button; it presses nothing on Instagram
- `background.js`: checks Facebook every 6 hours, talks to the app
- `popup.*`: the window behind the icon

## Tests
`npm ci`, then `npm test`.
