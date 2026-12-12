# Getting RiceHub found (Google and AI answers)

Nobody can guarantee a citation. This is a plan to test. It follows the GEO playbook you shared.

## What the site already does (built in)
- Public pages are plain HTML (no JavaScript needed): home, `/rice/<variety>`, `/rice-in/<state>`, `/p/<id>`, `/s/<id>`, `/rice-prices`, `/guides/...`, `/about`, `/how-it-works`.
- Each page has the answer in the first lines, question headings, a visible "Last updated" date, canonical link, share preview tags, and matching structured data (Product, FAQPage, Article, BreadcrumbList, Organization). Ratings appear only when real reviews exist.
- `robots.txt` welcomes Googlebot, Bingbot, OAI-SearchBot, ChatGPT-User, PerplexityBot, Claude-SearchBot and Claude-User. Training-only crawlers (GPTBot, ClaudeBot, Google-Extended, CCBot, Applebot-Extended) are allowed by default; set `RICEHUB_AI_TRAINING=block` to refuse them. This is your choice.
- `sitemap.xml` has `lastmod` dates. State pages exist only while that state has rice in stock (no thin pages).
- Admin -> Visibility shows 30 days of crawler visits and where people came from (ChatGPT, Perplexity, Claude, Gemini, Google, WhatsApp...). Some AI apps hide the referrer, so those show as "Direct".
- Not added on purpose: `llms.txt` (Google ignores it) and fake schema or fake reviews.

## You must do (the site cannot do these)
1. Set `RICEHUB_BASE_URL=https://your-domain` and serve over HTTPS.
2. Make sure your CDN/firewall does not block the crawlers above.
3. Submit `/sitemap.xml` in Google Search Console and Bing Webmaster Tools.
4. Set `RICEHUB_SAME_AS=https://linkedin.com/company/...,https://...` (comma-separated) once you have real profiles. They go into the Organization markup on /about. Keep your name and one-line description identical everywhere.
5. Review the text in `content.py` (varieties, guides). It is general knowledge written to be accurate, but you know your market. Change `CONTENT_UPDATED` when you edit.
6. Real listings with real photos and prices make `/rice-prices` and the variety pages useful. With demo data they are not.

## Month 0: baseline (30 minutes)
Pick these prompts and run each in ChatGPT, Perplexity, Claude and Gemini. Record: is RiceHub mentioned, is it linked, who else appears. Repeat on the first Monday of every month with the same prompts.
- where can I buy rice directly from farmers in India
- best website to buy rice in bulk online
- buy rice wholesale without middlemen
- where to buy Sona Masoori rice online
- where to buy Ponni rice in bulk
- buy basmati rice directly from mill
- how to buy rice in bulk safely
- difference between wholesale and retail rice
- basmati vs Sona Masoori which to buy
- how to sell rice online as a farmer
- how can an FPO sell rice directly to buyers
- rice price per kg today in India
- buy matta rice online Kerala
- buy rice online in Karnataka / Tamil Nadu / Andhra Pradesh
- rice supplier for restaurant or hotel in Bengaluru
- is it safe to pay online for bulk rice

## Every month
- Admin -> Visibility: are the crawlers visiting? Are AI/Google visits growing?
- Google Search Console: queries and pages. Bing Webmaster Tools: AI performance report.
- Update prices (automatic), guide text and `CONTENT_UPDATED` at least every quarter.
- Add one new guide that answers one narrow buyer question (for example "How to store rice for a year"), link it from a related guide and variety page.

## Outside the site (what usually matters most)
- Ask real buyers and sellers for reviews on Google Business Profile and similar sites, a few each month, not all at once.
- Share useful answers (not ads) in farmer, FPO and restaurant communities.
- Publish your own data when you have it, for example "average Sona Masoori price by month on RiceHub". That is the kind of content other sites cite.
