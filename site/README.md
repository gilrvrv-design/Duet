# The Duet web page

The source of [xylophonebot.com](https://xylophonebot.com/): what Duet is, how the
robot and the LED guide work, and where the build stands. It is one static page,
`index.html`, with its photos (`img/`) and the build video (`video/`). It loads its fonts
from Google Fonts and three.js from cdnjs; nothing else.

The site is served by Netlify, which adds its own analytics tag when it serves the page;
that tag is not part of the source.

To view it locally:

```bash
python3 -m http.server -d site 8080
```

then open http://localhost:8080.
