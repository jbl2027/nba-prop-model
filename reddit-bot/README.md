# PropPredictor bot

Posts PropPredictor's daily NBA and college basketball write-ups (text, tables and graphics) to r/PropPredictor, the
project's own subreddit, as u/proppredictorbot.

## How it works

PropPredictor's backend builds each post from its own model data and, when the post is due, sends it to this app's
external endpoint. The app uploads the graphics to Reddit (`media.upload` with data URLs) and submits the post as rich
text. The daily highlights post is stickied.

## External endpoints

- `POST /external/post` (global scope, managed token): receives one post (`title`, `flair`, rich-text blocks, `sticky`,
  and the images as data URLs), publishes it to r/PropPredictor and answers with the new post's id and link. Called only by
  PropPredictor's own backend, a few times a day.

## Fetch domains

None. The app makes no outbound HTTP requests.

## Data

The app stores no user data and reads nothing from Reddit users. It only creates posts in r/PropPredictor.
