# The Deglutenator

Paste a recipe or upload a photo of one. You get back a gluten-free version that works, and a vegan one if you
switch that on. Every change is marked, with a short reason and its sources.

It uses store-bought ingredients and ordinary kitchen equipment: oven, stovetop, air fryer or slow cooker. If it
doesn't know a tested method for a dish, it says so instead of guessing.

**Always read labels.** This app can't promise that a dish is safe for celiac disease.

## How it converts

1. It reads the whole recipe and works out the dish and what the flour, eggs and dairy do in it.
2. It checks the batch size and pan you asked for. If they can't work, it picks better ones and says why.
3. It picks the matching rules: your own techniques first, then published methods. Each published rule needs two
   independent sources.
4. The AI rewrites the recipe using only those rules, with the amounts in every step. It can suggest products, but
   only the ones in `knowledge/brands.yml`.
5. Code checks the result for leftover gluten or animal products, lost ingredients and odd amounts. A recipe that
   fails twice isn't shown. If the amounts in the steps still don't add up, it's shown with a warning.

Tick "Make it fancy" for bolder flavors and advanced techniques that need special tools.

Recipes and photos aren't saved.

## Use it from an AI assistant

The app also serves two tools over [MCP](https://modelcontextprotocol.io), the way ChatGPT, Claude and others connect
to outside tools. They need no password, and the assistant does the writing on its own plan.

- **Get the rules** returns the tested rules, size, pan and brands for a dish, and a guide to writing the recipe.
- **Check a recipe** runs the same checks as the website. It returns what to fix, or the finished recipe.

A skill beside them, `src/deglutenator/skills/convert-recipe/SKILL.md`, is for an assistant that holds notes about the
person it works for. It says which notes to use, what never to send, and what can be restyled. Assistants that don't
load skills get the short version in the server's instructions.

The tools work from the knowledge base alone and can't reach your ChatGPT sign-in. They save nothing. Each address
gets 60 requests a minute, and everyone together gets 300. Set `DEGLUTENATOR_AGENTS=0` to switch them off.

To try your own copy with Claude Code:

```sh
claude mcp add --transport http deglutenator http://127.0.0.1:8000/mcp
```

## Run it yourself

You need Python 3.12 or newer, [uv](https://docs.astral.sh/uv/) and a ChatGPT Plus or Pro plan.

```sh
git clone https://github.com/six7media/deglutenator && cd deglutenator
uv sync
DEGLUTENATOR_SETUP=1 DEGLUTENATOR_HTTP=1 uv run python -m deglutenator
```

Open <http://127.0.0.1:8000>, set a password, then connect ChatGPT in Settings. The password encrypts your ChatGPT
sign-in and can't be recovered. After setup, leave out `DEGLUTENATOR_SETUP=1`.

Each copy is for one person on their own plan. OpenAI's terms don't let you share your plan with visitors.
`.env.example` lists every setting. Put your own name and
contact in `footer.json`, or set its `mode` to `none`, and check that `src/deglutenator/templates/privacy.html` is
true for your copy. To use a container, build the `Containerfile` and mount a volume at `/data`.

## Teach it your techniques

Edit `knowledge/techniques.yml`, or point `DEGLUTENATOR_TECHNIQUES` at your own file, then restart. Your rules come
before the published ones and can replace them. The file explains its format. `knowledge/style.md` sets how
finished recipes are written, in plain English, and `knowledge/fancy.md` does the same for "Make it fancy".
`knowledge/pans.yml` lists the pans, what they hold and what they suit. Nobody can change any of them from the website.

After a change, use the Tests page. It converts the 27 recipes in `knowledge/test-recipes.yml`
with vegan off and on, using your plan.

## Check a change

```sh
uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run pytest
```

## License

GPL-3.0-or-later. Fonts and libraries are listed in [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md).
