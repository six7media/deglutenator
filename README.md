# The Deglutenfier

Paste a recipe or upload a photo of one. You get back a gluten-free version that works, and a vegan one if you
switch that on. Every change is marked, with a short reason and its sources.

It uses store-bought ingredients and ordinary kitchen equipment: oven, stovetop, air fryer or slow cooker. If it
doesn't know a tested method for a dish, it says so instead of guessing.

**Always read labels.** This app can't promise that a dish is safe for celiac disease.

## How it converts

1. It reads the whole recipe and works out the dish and what the flour, eggs and dairy do in it.
2. It picks the matching rules: your own techniques first, then published methods. Each published rule needs two
   independent sources.
3. The AI rewrites the recipe using only those rules.
4. Code checks the result for leftover gluten or animal products, lost ingredients and odd amounts. A recipe that
   fails twice isn't shown.

Recipes and photos aren't saved.

## Run it yourself

You need Python 3.12 or newer, [uv](https://docs.astral.sh/uv/) and a ChatGPT Plus or Pro plan.

```sh
git clone https://github.com/six7media/deglutenfier && cd deglutenfier
uv sync
DEGLUTENFIER_SETUP=1 DEGLUTENFIER_HTTP=1 uv run python -m deglutenfier
```

Open <http://127.0.0.1:8000>, set a password, then connect ChatGPT in Settings. The password encrypts your ChatGPT
sign-in and can't be recovered. After setup, leave out `DEGLUTENFIER_SETUP=1`.

Each copy is for one person on their own plan. OpenAI's terms don't let you share your plan with visitors.
`.env.example` lists every setting. To use a container, build the `Containerfile` and mount a volume at `/data`.

## Teach it your techniques

Edit `knowledge/techniques.yml`, or point `DEGLUTENFIER_TECHNIQUES` at your own file, then restart. Your rules come
before the published ones and can replace them. The file explains its format. Nobody can change it from the website.

After a change, use "Run the test recipes" in Settings. It converts the 20 recipes in `knowledge/test-recipes.yml`
with vegan off and on, using your plan.

## Check a change

```sh
uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run pytest
```

## License

GPL-3.0-or-later. Fonts and libraries are listed in [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md).
