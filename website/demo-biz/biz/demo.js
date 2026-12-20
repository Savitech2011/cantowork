/* ═══════════════════════════════════════════════════════════════════════
   Business Builder — DEMO DRIVER (development only)
   Loaded only with business.html?demo=1. It fakes the server: answers the
   API locally and plays a scripted shift as backend events, so every screen
   and the event contract can be built and checked before Canto's engine
   exists. Nothing here touches the network; the page labels itself "Demo".
   Add &skip=1 to jump straight to a business that is mid-shift.
   ═══════════════════════════════════════════════════════════════════════ */
(function () {
  const now = () => Date.now() / 1000;
  const sleep = (ms) => new Promise((r) => { let left = ms; const step = () => { if (window.__cwPaused) return setTimeout(step, 150); if (left <= 0) return r(); const d = Math.min(150, left); left -= d; setTimeout(step, d); }; step(); });
  let seq = 0, S = null, nid = 0;
  const id = (p) => `${p}${++nid}`;
  const speed = Number(Biz.params.get("speed") || 1);
  const wait = (ms) => sleep(ms / speed);

  function ev(app, action, phase, label, payload = {}, patch = null, actor = "canto") {
    const e = { seq: ++seq, ts: now(), actor, app, action, phase, target: `${app}.${action}`, label, payload, patch };
    Biz.pushEvent(e);
  }
  function patch(p) { Biz.applyPatch(p); }

  const art = (a, b, glyph) => "data:image/svg+xml;utf8," + encodeURIComponent(`<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 400"><defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="${a}"/><stop offset="1" stop-color="${b}"/></linearGradient></defs><rect width="400" height="400" fill="url(#g)"/><circle cx="300" cy="90" r="60" fill="#fff" opacity=".18"/><path d="M200 330c0-90 10-150 70-200-60 20-90 70-80 140-30-60-80-80-140-80 70 30 110 70 150 140z" fill="#fff" opacity=".9"/>${glyph || ""}</svg>`);
  const SITE = `<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Fernway — office plant care in Austin</title>
<link rel="stylesheet" href="/assets/fonts/fonts.css?v=1">
<style>
*{box-sizing:border-box}
:root{--g:#1d4d35;--g2:#2c6b4a;--sage:#cfe3d2;--cream:#f5f1e8;--paper:#fbf9f4;--ink:#17241c;--muted:#5b6a60;--line:rgba(23,36,28,.1)}
body{margin:0;font-family:Inter,system-ui,sans-serif;color:var(--ink);background:var(--paper);-webkit-font-smoothing:antialiased}
a{color:inherit;text-decoration:none}
.w{max-width:1120px;margin:0 auto;padding:0 28px}
nav{display:flex;align-items:center;justify-content:space-between;padding:22px 0}
.logo{display:flex;align-items:center;gap:10px;font-family:Fraunces,Georgia,serif;font-size:23px;letter-spacing:-.01em}
.logo svg{width:28px;height:28px}
.links{display:flex;gap:28px;font-size:14.5px;color:var(--muted)}
.btn{display:inline-flex;align-items:center;gap:8px;padding:12px 20px;border-radius:999px;font-size:14.5px;font-weight:500;background:var(--g);color:#fff}
.btn.ghost{background:transparent;color:var(--ink);box-shadow:inset 0 0 0 1px var(--line)}
.hero{display:grid;grid-template-columns:1.05fr 1fr;gap:56px;align-items:center;padding:36px 0 72px}
.kick{display:inline-flex;align-items:center;gap:8px;font-size:13.5px;color:var(--g2);background:var(--sage);padding:6px 12px;border-radius:999px}
.kick i{width:6px;height:6px;border-radius:50%;background:var(--g2)}
h1{font-family:Fraunces,Georgia,serif;font-weight:400;font-size:clamp(32px,5.2vw,62px);line-height:1.02;letter-spacing:-.025em;margin:18px 0 20px}
h1 em{font-style:italic;color:var(--g2)}
.lead{font-size:18px;line-height:1.6;color:var(--muted);margin:0 0 28px;max-width:470px}
.row{display:flex;gap:10px;flex-wrap:wrap;align-items:center}
.meta{display:flex;gap:22px;margin-top:30px;font-size:13.5px;color:var(--muted)}
.meta b{display:block;font-size:15px;color:var(--ink);font-weight:600}
.photo{position:relative;border-radius:26px;overflow:hidden;background:linear-gradient(160deg,#dfe9dc,#a9c7ad 55%,#5f8f6d);aspect-ratio:4/5}
.photo img{display:block;width:100%;height:100%;object-fit:cover}
.badge{position:absolute;left:18px;bottom:18px;right:18px;display:flex;align-items:center;gap:12px;padding:14px 16px;border-radius:18px;background:rgba(251,249,244,.92);backdrop-filter:blur(8px);font-size:13.5px;color:var(--muted)}
.badge b{display:block;color:var(--ink);font-size:14.5px}
.badge span.ic{flex:none;width:36px;height:36px;border-radius:50%;background:var(--sage);display:grid;place-items:center;color:var(--g)}
section{padding:80px 0}
.alt{background:var(--cream)}
.sh{display:flex;justify-content:space-between;align-items:end;gap:30px;margin-bottom:38px}
h2{font-family:Fraunces,Georgia,serif;font-weight:400;font-size:clamp(30px,3.6vw,42px);line-height:1.08;letter-spacing:-.02em;margin:0}
.sh p{margin:0;max-width:380px;color:var(--muted);line-height:1.6}
.steps{display:grid;grid-template-columns:repeat(3,1fr);gap:18px}
.step{padding:28px;border-radius:22px;background:var(--paper);box-shadow:inset 0 0 0 1px var(--line)}
.step .n{font-family:Fraunces,Georgia,serif;font-size:15px;color:var(--g2)}
.step b{display:block;font-size:18px;margin:14px 0 8px;letter-spacing:-.01em}
.step p{margin:0;color:var(--muted);line-height:1.6;font-size:15px}
.gal{display:grid;grid-template-columns:repeat(3,1fr);gap:18px}
.gal figure{margin:0}
.gal .ph{border-radius:20px;overflow:hidden;aspect-ratio:1;background:linear-gradient(160deg,#e7efe3,#b7d1b9)}
.gal .ph img{display:block;width:100%;height:100%;object-fit:cover}
.gal figcaption{margin-top:12px;font-size:15px;font-weight:500}
.gal figcaption span{display:block;font-weight:400;color:var(--muted);font-size:13.5px;margin-top:2px}
.price{display:grid;grid-template-columns:1fr 1fr;gap:18px}
.card{padding:32px;border-radius:24px;background:var(--paper);box-shadow:inset 0 0 0 1px var(--line)}
.card.dark{background:var(--g);color:#eaf2ea;box-shadow:none}
.card .amt{font-family:Fraunces,Georgia,serif;font-size:46px;letter-spacing:-.02em;margin:10px 0 4px}
.card .amt small{font-family:Inter,sans-serif;font-size:15px;opacity:.7}
.card ul{list-style:none;padding:0;margin:20px 0 26px;display:grid;gap:10px;font-size:15px}
.card li{display:flex;gap:10px}
.card li::before{content:"";flex:none;width:18px;height:18px;margin-top:1px;border-radius:50%;background:var(--sage) url("data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 18 18'><path d='M5 9.3l2.6 2.5L13 6.5' fill='none' stroke='%231d4d35' stroke-width='1.8' stroke-linecap='round' stroke-linejoin='round'/></svg>") center/18px no-repeat}
.card.dark .btn{background:#fff;color:var(--g)}
.card.dark .muted{color:#b9cfbd}
.muted{color:var(--muted);font-size:14.5px;line-height:1.6;margin:0}
.cta{border-radius:28px;background:var(--g);color:#fff;padding:56px;display:flex;justify-content:space-between;align-items:center;gap:30px}
.cta h2{color:#fff;max-width:520px}
.cta .btn{background:#fff;color:var(--g)}
footer{padding:40px 0 50px;display:flex;justify-content:space-between;gap:20px;color:var(--muted);font-size:13.5px}
@media (max-width:620px){.hero{grid-template-columns:1fr}.photo{aspect-ratio:4/3}}
@media (max-width:760px){
  .w{padding:0 22px}.links{display:none}
  .hero{gap:30px;padding:18px 0 56px}.lead{font-size:16px}.meta{gap:16px}
  section{padding:56px 0}
  .sh{display:block}.sh p{margin-top:12px}
  .steps,.gal,.price{grid-template-columns:1fr}
  .gal{grid-template-columns:1fr 1fr}.gal figure:last-child{display:none}
  .cta{display:block;padding:36px 28px}.cta .btn{margin-top:22px}
  footer{display:block}footer span{display:block;margin-top:6px}
}
</style></head><body>
<div class="w">
  <nav>
    <a class="logo" href="#"><svg viewBox="0 0 28 28" aria-hidden="true"><circle cx="14" cy="14" r="14" fill="#1d4d35"/><path d="M14 21.5c0-6 1-9.6 5.4-12.8-4.6.9-7 3.9-6.6 8.6-2-3.6-5-4.8-8.6-4.6 4.4 1.6 7 4.2 9.8 8.8z" fill="#cfe3d2"/></svg>Fernway</a>
    <div class="links"><a href="#how">How it works</a><a href="#plants">Plants</a><a href="#pricing">Pricing</a></div>
    <a class="btn" href="#book">Book a free audit</a>
  </nav>
  <header class="hero">
    <div>
      <span class="kick"><i></i>Office plant care in Austin</span>
      <h1>Healthy office plants, <em>zero effort.</em></h1>
      <p class="lead">We bring, place and care for the plants in your office: watering, pruning and swapping anything that struggles. One monthly price, no dead plants.</p>
      <div class="row"><a class="btn" href="#book">Get a free plant audit</a><a class="btn ghost" href="#pricing">See pricing</a></div>
      <div class="meta"><div><b>From $149</b>a month</div><div><b>Every 2 weeks</b>care visits</div><div><b>Free</b>replacements</div></div>
    </div>
    <div class="photo"><img src="fernway/hero.jpg" alt="A bright office with plants between the desks" onerror="this.remove()">
      <div class="badge"><span class="ic"><svg width="18" height="18" viewBox="0 0 18 18" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"><path d="M9 3v12M3 9h12"/></svg></span><div><b>Free first audit</b>We check light and space, then suggest plants that will thrive.</div></div>
    </div>
  </header>
</div>
<section class="alt" id="how"><div class="w">
  <div class="sh"><h2>How it works</h2><p>Three steps from bare desks to a greener office. You never water a thing.</p></div>
  <div class="steps">
    <div class="step"><span class="n">01</span><b>Free audit</b><p>We visit, check light and space, and suggest plants that will thrive where your team works.</p></div>
    <div class="step"><span class="n">02</span><b>We install</b><p>Plants, planters and placement handled in one visit, usually within a week.</p></div>
    <div class="step"><span class="n">03</span><b>We care</b><p>Fortnightly visits to water, prune and clean. Anything unhappy gets replaced free.</p></div>
  </div>
</div></section>
<section id="plants"><div class="w">
  <div class="sh"><h2>Plants that like offices</h2><p>Hardy, low-light favourites in calm, neutral planters that suit any workspace.</p></div>
  <div class="gal">
    <figure><div class="ph"><img src="fernway/plant-1.jpg" alt="" onerror="this.remove()"></div><figcaption>Snake plant<span>Low light, low fuss</span></figcaption></figure>
    <figure><div class="ph"><img src="fernway/plant-2.jpg" alt="" onerror="this.remove()"></div><figcaption>Fiddle-leaf fig<span>A statement for bright corners</span></figcaption></figure>
    <figure><div class="ph"><img src="fernway/plant-3.jpg" alt="" onerror="this.remove()"></div><figcaption>Golden pothos<span>Trails over shelves and desks</span></figcaption></figure>
  </div>
</div></section>
<section class="alt" id="pricing"><div class="w">
  <div class="sh"><h2>Simple monthly pricing</h2><p>No contracts to decode. Installation is free on a 6-month plan.</p></div>
  <div class="price">
    <div class="card"><b>Small office</b><div class="amt">$149<small> /month</small></div><p class="muted">Up to 12 plants</p>
      <ul><li>Plants, planters and installation</li><li>Care visits every 2 weeks</li><li>Free replacement for any plant that struggles</li></ul>
      <a class="btn ghost" href="#book">Book a free audit</a></div>
    <div class="card dark"><b>Growing team</b><div class="amt">$289<small> /month</small></div><p class="muted">Around 25 plants</p>
      <ul><li>Everything in Small office</li><li>A plant plan for every floor</li><li>Seasonal swaps for meeting rooms</li></ul>
      <a class="btn" href="#book">Book a free audit</a></div>
  </div>
</div></section>
<section id="book"><div class="w">
  <div class="cta"><h2>See what your office could look like.</h2><a class="btn" href="#">Book a free plant audit</a></div>
  <footer><span>© Fernway · Austin, Texas</span><span>hello@fernway.example</span></footer>
</div></section>
</body></html>
`;

  function baseState(mode, text) {
    return {
      business: { id: "b_demo", name: "", tagline: "", mode, source: text, stage: "onboarding", profile: {}, plan: { steps: null }, policy: { mode: "ask_first" }, settings: { work_hours: { on: true, start: "09:00", end: "18:00", days: [0, 1, 2, 3, 4] }, max_workers: 3, daily_new_emails: 20 }, shift: { status: "idle" }, created: now() },
      employee: { name: "Canto" }, goals: [], suggestions: [], tasks: [], workers: [], approvals: [], assets: [], posts: [], campaigns: [], schedule: [], events: [], shifts: [],
      research: [], pages: [], leads: [], mail: [], conversations: [], chat: [], site: { versions: [] },
      connections: { gmail: true, vercel: false, instagram: true, linkedin: false, metaads: false, googleads: false, stripe: false },
    };
  }

  const PLAN = {
    ready: true, name: "Fernway", tagline: "Office plant care for Austin teams — installed, watered and replaced for one monthly price",
    offer: "Plants, pots, installation and fortnightly care for offices. Free replacement for anything that struggles.",
    audience: "Austin offices and coworking spaces with 15–150 people, usually reached through office or facilities managers.",
    pricing: "From $149/month for up to 12 plants; free first audit.",
    why: "Local searches for “office plant service Austin” are steady, the two main competitors book 3+ weeks out, and none publish prices — a clear opening for a fast, transparent service.",
    goals: ["Launch the website with online audit booking", "Find 40 well-matched Austin offices and email the best 20", "Book 5 free plant audits", "Win the first 2 paying offices"],
    channels: ["Cold email to office managers", "LinkedIn", "Google Business profile", "Instagram"],
  };

  /* ── the scripted first shift ── */
  async function firstShift() {
    patch({ set: { "business.stage": "active", "business.shift": { status: "working", current: "Snapshot of your competitors", started: now() } }, add: { shifts: { id: "sh1", started: now(), summary: "First shift — research, website and first customers." } } });
    Biz.fire("state", Biz.state);
    await wait(900);
    ev("research", "run", "start", "Researching office plant services in Austin", { report: "r1" }, { add: { research: { id: "r1", title: "Competitors — office plant care in Austin", status: "running", steps: [], created: now() } } });
    const steps = [
      { kind: "query", text: "office plant service Austin pricing" },
      { kind: "source", text: "GreenDesk Plantscapes — Services", url: "https://greendesk.example/services" },
      { kind: "query", text: "plant rental for offices Austin reviews" },
      { kind: "source", text: "Leafline Interiors — Commercial plants", url: "https://leafline.example/commercial" },
      { kind: "source", text: "r/Austin — anyone use an office plant service?", url: "https://www.reddit.com/r/Austin/" },
    ];
    for (const s of steps) {
      await wait(900);
      const r = Biz.state.research.find((x) => x.id === "r1");
      r.steps.push({ ...s, ts: now() });
      ev("research", "run", "progress", s.kind === "query" ? `Searching “${s.text}”` : `Reading ${s.text}`, { report: "r1" });
    }
    await wait(500);
    ev("browser", "read", "done", "Read GreenDesk's service page", { page: "p1" }, { add: { pages: { id: "p1", url: "https://greendesk.example/services", title: "GreenDesk Plantscapes — Office plant services", ts: now(), excerpt: "We design and maintain living spaces for Austin's best workplaces. Every installation is custom-quoted after a consultation.\n\nMaintenance visits are scheduled every two weeks. Current lead time for new installations is approximately 3–4 weeks.", highlights: ["custom-quoted after a consultation", "3–4 weeks"] } } });
    await wait(1400);
    const md = `## What we found\n\nTwo established competitors serve Austin offices. **Neither publishes prices**, and both quote **3–4 weeks** to install.\n\n| | GreenDesk | Leafline |\n|---|---|---|\n| Price shown | No (quote) | No (quote) |\n| Lead time | 3–4 weeks | ~3 weeks |\n| Replacement | Extra fee | Included |\n\n## Openings for Fernway\n\n- **Transparent pricing** from $149/month — people searching want a number.\n- **Install within a week** — beats both on speed.\n- **Free audit** lowers the first step for office managers.\n\n## Who to reach first\n\nCoworking spaces and tech offices of 15–150 people in Downtown, East Austin and the Domain. The person who decides is usually the office or workplace manager.`;
    ev("research", "run", "done", "Saved a competitor snapshot", { report: "r1" }, { upd: { research: { id: "r1", status: "done", md, sources: steps.filter((s) => s.url).map((s) => ({ title: s.text, url: s.url })) } }, add: { assets: { id: "a1", kind: "report", title: "Competitor snapshot", created: now(), fresh: true, meta: { md } } } });

    await wait(800);
    patch({ set: { "business.shift.current": "Finding offices that need plants" }, add: { workers: { id: "w1", name: "Riley", role: "Lead researcher", status: "working", progress: "Looking for Austin offices with 15–150 people", color: "#0e8f7a", created: now() } } });
    ev("worker", "hire", "done", "Brought in Riley to research leads while I build the website", {});
    await wait(300);
    ev("leads", "find", "start", "Finding Austin offices with 15–150 people", { loading: true }, null, "worker:w1");

    // Canto builds the site in parallel
    await wait(700);
    ev("build", "site", "start", "Building your website", {}, { set: { "site.building": true } });
    const LEADS = [
      ["Dana Ortiz", "Brightline Coworking", "Community manager", "East Austin", 92, "Coworking space, 140 desks, posts about wellness perks; no plants visible in photos.", "published", "replied"],
      ["Marcus Lee", "Northgate Analytics", "Office manager", "Domain", 88, "60-person data team, recently moved into a new office (press release, Oct).", "published", "contacted"],
      ["Priya Shah", "Copperleaf Studio", "Studio lead", "Downtown", 81, "Design studio, 25 people, Instagram shows a bright but empty office.", "verified", "drafted"],
      ["Tom Becker", "Lakeside Legal", "Practice manager", "Downtown", 74, "Law office, 40 staff; reception photos show artificial plants.", "published", "researched"],
      ["Aisha Grant", "Hatch & Co.", "Ops manager", "South Congress", 70, "Creative agency, 30 people, hiring a workplace coordinator.", "pattern", "researched"],
      ["Leo Park", "Fieldwork Labs", "Founder", "East Austin", 66, "18-person startup in a new loft space.", "accept_all", "new"],
      ["Grace Kim", "Union Desk", "Space manager", "Mueller", 79, "Coworking, 90 members, runs monthly member events.", "published", "new"],
      ["Sam Rivera", "Orbit Dental Group", "Practice admin", "Round Rock", 58, "Clinic with two waiting rooms — fits, but outside the core area.", "published", "new"],
      ["Nina Walsh", "Parkline Offices", "Building manager", "Domain", 84, "Manages a 6-floor office building with shared lobby.", "verified", "new"],
    ];
    for (let i = 0; i < LEADS.length; i += 3) {
      await wait(1300);
      const add = LEADS.slice(i, i + 3).map(([name, company, role, loc, fit, why, conf], k) => ({ id: `l${i + k}`, name, company, role, location: loc, fit, fit_why: why, email_conf: conf, email: conf === "pattern" ? `aisha@hatchco.example` : `${name.split(" ")[0].toLowerCase()}@${company.split(" ")[0].toLowerCase()}.example`, source: company.includes("Cowork") || company.includes("Desk") ? "Coworking directory" : "Company website", source_url: `https://${company.split(" ")[0].toLowerCase()}.example`, stage: "researched", facts: [{ k: "Team size", v: why.split(",")[0], src: `https://${company.split(" ")[0].toLowerCase()}.example/about` }] }));
      ev("leads", "find", "progress", `Found ${Math.min(i + 3, LEADS.length)} offices so far`, { lead: add[0].id }, { add: { leads: add } }, "worker:w1");
      patch({ upd: { workers: { id: "w1", progress: `Checked ${Math.min(i + 3, LEADS.length)} offices — scoring fit and checking emails` } } });
    }
    ev("leads", "find", "done", "Found 9 offices — 7 with an address Canto can use", {}, null, "worker:w1");
    patch({ upd: { workers: { id: "w1", status: "done", progress: "", result: "Found 9 offices, 7 with published or verified emails", finished: now() } } });

    await wait(600);
    ev("build", "site", "done", "Saved version 1 of your website", { version: "v1" }, { set: { "site.building": false, "site.versions": [{ id: "v1", n: 1, note: "First version — hero, how it works, audit booking", html: SITE, created: now() }] }, add: { assets: { id: "a2", kind: "site", title: "Website — version 1", created: now(), fresh: true, meta: {} } } });

    await wait(900);
    patch({ set: { "business.shift.current": "Writing to the best-matched office" } });
    const body = "Hi Dana,\n\nI saw Brightline's post about member wellness perks — plants are one of the cheapest ways to make a space feel calmer, and they're a perk members notice every day.\n\nFernway installs and looks after office plants in Austin for one monthly price, and we replace anything that struggles at no cost. We can usually install within a week.\n\nWould a free 20-minute plant audit of Brightline be useful? I can come by any morning next week.\n\nBest,\nThe Fernway team";
    ev("mail", "draft", "start", "Writing to Dana at Brightline Coworking", { folder: "waiting" });
    await wait(1600);
    ev("mail", "draft", "done", "Drafted an email to Dana — waiting for your OK", { folder: "waiting", mail: "m1" }, {
      add: {
        approvals: { id: "ap1", kind: "email", title: "Email to Dana at Brightline Coworking", status: "pending", created: now(), context: { why: "Brightline is the best match (92/100): 140 desks, wellness focus, no plants in photos.", checks: ["Address published on their site", "Not on your opt-out list", "Claims link to sources"] }, payload: { to: "dana@brightline.example", to_name: "Dana Ortiz", subject: "Plants for Brightline's members?", body } },
        mail: { id: "m1", folder: "waiting", to: "dana@brightline.example", to_name: "Dana Ortiz", subject: "Plants for Brightline's members?", body, ts: now(), lead: "l0", approval: "ap1", why: "Best match (92/100): 140 desks, wellness focus, no plants in photos.", checks: ["Address published on their site", "Not on your opt-out list", "Claims link to sources"] },
      },
      upd: { leads: { id: "l0", stage: "drafted" } },
    });

    await wait(1100);
    patch({ set: { "business.shift.current": "Making an Instagram post" } });
    const img = "fernway/post.png";
    ev("image", "make", "start", "Making a picture for Instagram", { asset: "a3" }, { add: { assets: { id: "a3", kind: "image", title: "Instagram — plant audit", created: now(), meta: { loading: true } } } });
    await wait(1500);
    ev("image", "make", "done", "Made a picture for Instagram", { asset: "a3" }, { upd: { assets: { id: "a3", fresh: true, meta: { url: img, size: "1080×1080" } } } });
    await wait(500);
    const cap = "Your office plants shouldn't be another job on the list. 🌿 Fernway installs, waters and replaces them for one monthly price — Austin offices, book a free plant audit (link in bio).";
    ev("social", "draft", "done", "Drafted an Instagram post — waiting for your OK", { post: "po1" }, {
      add: {
        posts: { id: "po1", network: "instagram", caption: cap, media: [{ kind: "image", url: img }], status: "waiting", approval: "ap2", best_time: "Tue 8:30 am — when Austin office managers check Instagram most", best_at: now() + 86400, created: now() },
        approvals: { id: "ap2", kind: "post", title: "Instagram post: free plant audits", status: "pending", created: now(), context: { why: "Introduces the free audit to local office managers." }, payload: { network: "instagram", caption: cap, image: img, best_time: "Tue 8:30 am" } },
      },
    });

    await wait(900);
    patch({
      set: { "business.shift": { status: "waiting", current: "Pick what I work on next", started: Biz.state.business.shift.started } },
      add: {
        suggestions: [
          { id: "s3", title: "Plan a month of Instagram posts", why: "Steady posting builds the local following that makes cold emails land warmer.", app: "schedule", rank: 0.6, state: "queued" },
          { id: "s2", title: "Draft a Facebook & Instagram ad for audits", why: "A small local ad ($5/day cap) can test which message books audits fastest.", app: "ads", rank: 0.7, state: "queued" },
          { id: "s1", title: "Email the next 5 best-matched offices", why: "Five more offices score 79+ and have published emails. Starting small protects your Gmail.", app: "mail", rank: 0.9, state: "shown" },
        ],
        schedule: [{ id: "sc1", kind: "post", title: "Instagram: plant audits", at: now() + 86400 }, { id: "sc2", kind: "followup", title: "Follow up with Marcus", at: now() + 3 * 86400 }, { id: "sc3", kind: "check", title: "Check replies", at: now() + 4 * 3600 }],
      },
    });
    ev("chat", "say", "done", "First pass done: competitor snapshot, website v1, 9 leads, 1 email and 1 post waiting for your OK. Pick what I do next.", {});
    Biz.fire("state", Biz.state);
  }

  /* ── responses to the owner ── */
  async function afterApproveEmail(edits) {
    const m = Biz.state.mail.find((x) => x.id === "m1");
    if (edits && edits.body) m.body = edits.body;
    ev("mail", "send", "done", "Sent the email to Dana from your Gmail", { folder: "sent", mail: "m1" }, { upd: { mail: { id: "m1", folder: "sent", ts: now() }, leads: { id: "l0", stage: "contacted" } } });
    await wait(5000);
    const reply = "Hi! Funny timing — we've been talking about adding greenery to the lounge. Could you come Tuesday at 10? Also, what would ~25 plants cost per month?";
    ev("mail", "reply", "done", "Dana replied — wants an audit on Tuesday", { folder: "replies", mail: "m2" }, {
      add: {
        mail: { id: "m2", folder: "replies", from: "dana@brightline.example", from_name: "Dana Ortiz", subject: "Re: Plants for Brightline's members?", body: reply, ts: now(), lead: "l0", reply_draft: "Tuesday at 10 works — I'll see you then. For about 25 plants the price is $289/month, including care visits and free replacements. I'll bring a short proposal to the audit." },
        conversations: { id: "c1", network: "email", who: "Dana Ortiz", unread: true, messages: [{ from: "us", text: "Would a free 20-minute plant audit of Brightline be useful?", ts: now() - 6 }, { from: "them", text: reply, ts: now() }], draft: "Tuesday at 10 works — I'll see you then. For about 25 plants it's $289/month, including care and free replacements.", approval: "ap3" },
        approvals: { id: "ap3", kind: "reply", title: "Reply to Dana: confirm Tuesday 10:00", status: "pending", created: now(), context: { why: "Confirms the audit and answers her price question with the plan's pricing." }, payload: { to: "dana@brightline.example", to_name: "Dana Ortiz", subject: "Re: Plants for Brightline's members?", body: "Hi Dana,\n\nTuesday at 10 works — see you then. For about 25 plants it's $289/month, including fortnightly care and free replacements. I'll bring a short proposal.\n\nBest,\nThe Fernway team" } },
        schedule: { id: "sc4", kind: "task", title: "Plant audit — Brightline", at: nextTue10() },
      },
      upd: { leads: { id: "l0", stage: "interested" } },
    });
  }
  function nextTue10() { const d = new Date(); d.setDate(d.getDate() + ((9 - d.getDay()) % 7 || 7)); d.setHours(10, 0, 0, 0); return d / 1000; }

  async function explore(s) {
    patch({ upd: { suggestions: { id: s.id, state: "explored" } }, del: { suggestions: s.id }, set: { "business.shift": { ...Biz.state.business.shift, status: "working", current: s.title } } });
    Biz.fire("state", Biz.state);
    if (s.app === "ads") {
      ev("image", "make", "start", "Making the ad picture", { asset: "a4" }, { add: { assets: { id: "a4", kind: "image", title: "Ad — free plant audit", created: now(), meta: { loading: true } } } });
      await wait(1600);
      const img = "fernway/ad.png";
      ev("image", "make", "done", "Made the ad picture", { asset: "a4" }, { upd: { assets: { id: "a4", meta: { url: img, size: "1080×1080" } } } });
      await wait(600);
      ev("ads", "draft", "done", "Drafted a local ad — needs your OK to spend", { campaign: "ca1" }, {
        add: {
          campaigns: { id: "ca1", platform: "metaads", name: "Free plant audit — Austin offices", objective: "Leads", status: "waiting", approval: "ap4", daily_budget: 5, total_cap: 70, currency: "USD", audience: { location: "Austin, 10 mi", age: "25–55", interests: "Office management, coworking" }, creative: { image: img, headline: "Office plants, handled.", text: "Installed, watered and replaced for one monthly price. Book a free plant audit." }, created: now() },
          approvals: { id: "ap4", kind: "ad_launch", title: "Run a $70 test ad on Facebook & Instagram", status: "pending", created: now(), context: { why: "A two-week test to see which message books audits fastest." }, payload: { name: "Free plant audit — Austin offices", daily: 5, total: 70, currency: "USD", platform_name: "Your Meta ad account", dates: "14 days" } },
        },
      });
    } else if (s.app === "mail") {
      for (const l of ["l6", "l8", "l1"]) {
        const lead = Biz.state.leads.find((x) => x.id === l); if (!lead) continue;
        ev("mail", "draft", "start", `Writing to ${lead.name} at ${lead.company}`, { folder: "waiting" });
        await wait(1200);
        const mid = id("m"), aid = id("ap");
        const body = `Hi ${lead.name.split(" ")[0]},\n\n${lead.fit_why.split(";")[0]} — plants are one of the simplest upgrades for a space like ${lead.company}.\n\nFernway installs and cares for office plants in Austin for one monthly price, with free replacements. Would a free 20-minute plant audit be useful?\n\nBest,\nThe Fernway team`;
        ev("mail", "draft", "done", `Drafted an email to ${lead.name}`, { folder: "waiting", mail: mid }, {
          add: { mail: { id: mid, folder: "waiting", to: lead.email, to_name: lead.name, subject: `Plants for ${lead.company}?`, body, ts: now(), lead: l, approval: aid, why: `Fit ${lead.fit}/100 — ${lead.fit_why}`, checks: ["Address published or verified", "Not on your opt-out list"] }, approvals: { id: aid, kind: "email", title: `Email to ${lead.name} at ${lead.company}`, status: "pending", created: now(), context: { why: `Fit ${lead.fit}/100`, checks: ["Address published or verified"] }, payload: { to: lead.email, to_name: lead.name, subject: `Plants for ${lead.company}?`, body } } },
          upd: { leads: { id: l, stage: "drafted" } },
        });
      }
    } else {
      ev("docs", "sheet", "start", "Planning a month of posts", { asset: "a5" }, { add: { assets: { id: "a5", kind: "sheet", title: "Instagram plan — next 4 weeks", created: now(), meta: { loading: true } } } });
      await wait(1800);
      const rows = [["Week", "Post", "Format", "Best time"], ["1", "Before/after: an empty desk vs. a green one", "Carousel", "Tue 8:30"], ["1", "Meet the plants: snake plant (low light hero)", "Reel", "Thu 12:00"], ["2", "Office manager tip: 3 plants that survive weekends", "Carousel", "Tue 8:30"], ["2", "Behind the scenes: a care visit", "Reel", "Fri 9:00"], ["3", "Client story: Brightline's lounge", "Photo", "Wed 8:30"], ["4", "Free audit reminder", "Story + post", "Mon 9:00"]];
      ev("docs", "sheet", "done", "Saved a 4-week Instagram plan", { asset: "a5" }, { upd: { assets: { id: "a5", fresh: true, meta: { rows } } } });
    }
    await wait(700);
    patch({ set: { "business.shift": { ...Biz.state.business.shift, status: "waiting", current: "Pick what I work on next" } } });
    if (!Biz.state.suggestions.length) patch({ add: { suggestions: { id: id("s"), title: "Set up a Google Business profile", why: "Most “office plants Austin” searches show the map pack first.", app: "research", rank: 0.5, state: "shown" } } });
    Biz.fire("state", Biz.state);
  }

  /* ── fake API ── */
  async function api(path, opts = {}) {
    const m = (opts.method || (opts.body ? "POST" : "GET")).toUpperCase();
    const body = opts.body || {};
    if (path === "/api/biz" && m === "GET") return { businesses: S ? [{ id: "b_demo", name: S.business.name || "New business", stage: S.business.stage, pending: S.approvals.filter((a) => a.status === "pending").length }] : [] };
    if (path === "/api/biz" && m === "POST") {
      S = baseState(body.mode, body.text);
      S.business.plan.steps = null;
      setTimeout(onboardScript, 300);
      return { state: S };
    }
    if (path.startsWith("/api/biz/b_demo") && m === "GET" && !path.includes("/events")) return { state: S };
    if (path.startsWith("/api/plugins/")) return {};
    const sub = path.replace("/api/biz/b_demo", "");
    if (sub === "/plan/approve") {
      Object.assign(S.business, { name: body.plan.name || PLAN.name, tagline: body.plan.tagline, stage: "active" });
      S.business.policy.mode = body.mode;
      S.goals = (body.plan.goals || []).map((g, i) => ({ id: "g" + i, title: g }));
      setTimeout(firstShift, 600);
      return { ok: true };
    }
    if (sub === "/settings") return { ok: true };
    let r;
    if ((r = sub.match(/^\/suggestions\/(\w+)\/(explore|dismiss)$/))) {
      const s = S.suggestions.find((x) => x.id === r[1]); if (!s) return { ok: true };
      if (r[2] === "explore") explore(s);
      else { patch({ del: { suggestions: s.id } }); ev("suggest", "dismiss", "done", `Skipped “${s.title}”`); if (!S.suggestions.length) patch({ add: { suggestions: { id: id("s"), title: "Ask 3 local businesses for a testimonial swap", why: "Social proof helps the next emails.", app: "mail", rank: 0.4, state: "shown" } } }); Biz.fire("state", S); }
      return { ok: true };
    }
    if (sub === "/suggestions/shuffle") { S.suggestions.push(S.suggestions.shift()); Biz.fire("state", S); return { ok: true }; }
    if (sub === "/tasks") { patch({ add: { suggestions: { id: id("s"), title: body.title, why: "You asked for this.", app: "research", rank: 1, state: "shown" } } }); Biz.fire("state", S); return { ok: true }; }
    if (sub === "/shift/pause") { S.business.shift.status = "paused"; Biz.fire("state", S); return { ok: true }; }
    if (sub === "/shift/stop") { S.business.shift = { status: "stopped", current: "" }; Biz.fire("state", S); return { ok: true }; }
    if (sub === "/shift/start") { S.business.shift = { ...S.business.shift, status: S.suggestions.length ? "waiting" : "working", started: now() }; Biz.fire("state", S); return { ok: true }; }
    if (sub.startsWith("/workers/")) { return { ok: true }; }
    if (sub === "/site/publish") return { ok: true };
    return { ok: true };
  }

  async function onboardScript() {
    const labels = { idea: "Understanding your idea", website: "Reading your website", surprise: "Scanning for unmet demand" };
    const steps = [{ label: labels[S.business.mode] }, { label: "Researching the market and competitors" }, { label: "Finding who would buy it" }, { label: "Checking it can make money" }, { label: "Writing your plan" }];
    S.business.plan = { steps };
    for (let i = 0; i < steps.length; i++) {
      steps.forEach((s, j) => (s.state = j < i ? "done" : j === i ? "on" : ""));
      if (i === 1) steps[1].note = "3 competitors";
      if (i === 2) steps[2].note = "office managers";
      Biz.fire("patch", {});
      await wait(1500);
    }
    S.business.plan = { ...PLAN, steps };
    S.business.name = PLAN.name;
    Biz.fire("state", S);
  }

  function decide(aid, verdict, edits) {
    const a = S.approvals.find((x) => x.id === aid);
    if (!a) return;
    if (verdict === "save") { a.status = "saved"; Biz.fire("state", S); Biz.toast("Saved for later"); return; }
    a.status = verdict === "approve" ? "approved" : "declined";
    Biz.toast(verdict === "approve" ? "Approved" : "Declined — Canto will try something else");
    if (a.kind === "email") {
      const m = S.mail.find((x) => x.approval === aid);
      if (verdict === "approve") { if (aid === "ap1") afterApproveEmail(edits); else if (m) { m.folder = "sent"; ev("mail", "send", "done", `Sent the email to ${m.to_name}`, { folder: "sent", mail: m.id }); } }
      else if (m) { m.folder = "declined"; }
    } else if (a.kind === "post") {
      const p = S.posts.find((x) => x.approval === aid);
      if (p) { p.status = verdict === "approve" ? (edits && edits.post_at ? "scheduled" : "posted") : "set_aside"; if (edits && edits.post_at) p.post_at = edits.post_at; if (p.status === "posted") p.stats = { views: 0, likes: 0, comments: 0 }; }
      if (verdict === "approve") ev("social", "post", "done", p.status === "scheduled" ? "Scheduled the Instagram post" : "Posted to Instagram", { post: p && p.id });
    } else if (a.kind === "ad_launch") {
      const c = S.campaigns.find((x) => x.approval === aid);
      if (c) c.status = verdict === "approve" ? "running" : "draft";
      if (c && verdict === "approve") { c.stats = { spent: 0, clicks: 0, ctr: 0, cpc: null }; ev("ads", "launch", "done", "Launched the ad on your Meta account ($70 cap)", { campaign: c.id }); }
    } else if (a.kind === "reply") {
      const c = S.conversations.find((x) => x.approval === aid);
      if (c && verdict === "approve") { c.messages.push({ from: "us", text: c.draft, ts: now() }); c.draft = ""; ev("mail", "send", "done", "Replied to Dana — audit booked for Tuesday 10:00", { folder: "sent" }); }
      else if (c) c.draft = "";
      const m = S.mail.find((x) => x.id === "m2"); if (m) m.reply_draft = "";
    }
    Biz.fire("state", S);
  }

  function send(msg) {
    if (msg.type !== "chat") return true;
    setTimeout(() => {
      const t = msg.content.toLowerCase();
      let reply = "Got it — I'll add that to my list and fit it in after the current task.";
      if (/how|going|update|status/.test(t)) reply = `So far: a competitor snapshot, website **version 1**, **${S.leads.length} leads** (${S.leads.filter((l) => ["published", "verified"].includes(l.email_conf)).length} with usable emails), and ${S.approvals.filter((a) => a.status === "pending").length} things waiting for your OK.`;
      else if (/lead|customer/.test(t)) reply = "I'll look for more offices like Brightline — coworking spaces and tech teams of 15–150 people — and add them to Leads with a fit score.";
      Biz.fire("chat_reply", { content: reply });
    }, 1400 / speed);
    return true;
  }

  Biz.demo = { api, send, decide };

  if (Biz.params.get("skip") === "1") {
    S = baseState("idea", "Office plant care for Austin offices");
    Object.assign(S.business, { name: PLAN.name, tagline: PLAN.tagline, stage: "active", plan: PLAN });
    setTimeout(firstShift, 900);
  }
})();
