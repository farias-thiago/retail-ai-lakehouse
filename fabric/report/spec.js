/* Pages of the retail report snapshot: filters, KPIs, charts and blocks over datasets taken from the semantic
 * model with DAX. The measures repeat the model's definitions, including its period rules:
 *   YoY  same dates one year earlier, capped at the last sale date (2024 has sales through April 20);
 *   QoQ  quarter to date (up to the last selected date) against the same days of the previous quarter.
 * The sales cubes split each month of 2023–2024 at day 20 (part 1 = days 1–20), which is all the cap and the
 * 2024 QoQ need. With a month filter, Power BI's QoQ compares exact days (Apr 30 against Jan 30) that a monthly
 * cube cannot reproduce, so the card shows "—" there instead of an approximate number.
 * Every KPI returns `raw` values; build_html_report.py checks the default views against the model. */
function makeSpec(DATA, E) {
  const { sum, ratio, groupBy, fmt } = E;
  const S = DATA.static;
  const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  const monthLabels = Object.fromEntries(MONTHS.map((m, i) => [i + 1, m]));
  const [capYear, capMonth, capDay] = S.last_sale.split("-").map(Number);
  const one = (set) => (set && set.size === 1 ? [...set][0] : null);
  // the model's formats: "↑ 0.0%;↓ 0.0%;0.0%" (a zero change has no arrow)
  const pctTxt = (x) => (x == null ? "—" : x === 0 ? "0.0%" : `${x > 0 ? "↑" : "↓"} ${Math.abs(x * 100).toFixed(1)}%`);
  const ptsTxt = (x) => (x == null ? "—" : x === 0 ? "0.0 pts" : `${x > 0 ? "↑" : "↓"} ${Math.abs(x).toFixed(1)} pts`);
  const change = (cur, prev) => (cur == null || prev == null || !prev ? null : (cur - prev) / prev);
  const pts = (cur, prev) => (cur == null || prev == null ? null : (cur - prev) * 100);
  const tone = (x, upGood = true) => (x == null || x === 0 ? "flat" : x > 0 === upGood ? "good" : "bad");

  function card(name, value, context, spark, comps, primary) {
    const rows = comps
      .map(([label, text, x, upGood]) => `<div class="cmp"><span>${label}</span><b class="${tone(x, upGood)}">${text}</b></div>`)
      .join("");
    const trend = spark && spark.filter((v) => v != null).length > 1 ? E.spark(spark) : '<div class="nospark">Trend not applicable</div>';
    return `<div class="kcard${primary ? " primary" : ""}"><div class="kname">${name}</div><div class="kval">${value}</div>
      <div class="kctx">${context || ""}</div>${trend}<div class="cmps">${rows}</div></div>`;
  }

  // ── sales ──
  const AGE = S.age_bands;
  const salesFilters = [
    { id: "year", label: "Year", col: "year", datasets: ["sv", "so", "tp"], single: true, default: [S.default_year], values: S.years },
    { id: "month", label: "Month", col: "month", datasets: ["sv", "so"], values: [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12], labels: monthLabels },
    { id: "country", label: "Store country", col: "country", datasets: ["sv", "so"] },
    { id: "category", label: "Category", col: "category", datasets: ["sv", "tp"], single: true },
    { id: "member", label: "Loyalty member", col: "member", datasets: ["sv", "so"], values: [1, 0], labels: { 1: "Member", 0: "Not a member" } },
    { id: "continent", label: "Continent", col: "continent", datasets: ["sv", "so"] },
    { id: "age", label: "Age band", col: "age", datasets: ["sv", "so"], values: AGE },
  ];
  const net = (rs) => sum(rs, (r) => r.net);
  const cost = (rs) => sum(rs, (r) => r.cost);
  const margin = (rs) => ratio(net(rs) - cost(rs), net(rs));
  const capped = (r) => r.month < capMonth || (r.month === capMonth && r.part === 1);

  /* Values, orders and their prior-year and prior-quarter counterparts for the current filters. Orders come
   * from the order cube, or from the per-category distinct orders when a category is selected (single select,
   * so they stay exact). */
  function salesView(get) {
    const st = get.state;
    const Y = one(st.year);
    const byCat = st.category.size > 0;
    const pick = (o) => [get("sv", o), get("so", o)];
    const ordersOf = (sv, so) => (byCat ? sum(sv, (r) => r.orders) : sum(so, (r) => r.orders));
    const pack = (sv, so) => ({ net: net(sv), margin: margin(sv), orders: ordersOf(sv, so), aov: ratio(net(sv), ordersOf(sv, so)) });
    const [sv, so] = pick();
    let [psv, pso] = pick({ year: new Set([Y - 1]) });
    if (Y === capYear) [psv, pso] = [psv.filter(capped), pso.filter(capped)];
    let q = null;
    if (st.month.size === 0) {
      const [asv, aso] = pick({ year: null, month: null });
      const inY = (r) => r.year === Y;
      let cur, prev;
      if (Y === capYear) {
        // d = Apr 20: Apr 1–20 against Jan 1–20 (the cube's part 1 of January)
        const qStart = Math.floor((capMonth - 1) / 3) * 3 + 1, pStart = qStart - 3;
        cur = (r) => inY(r) && r.month >= qStart && (r.month < capMonth || (r.month === capMonth && r.part === 1));
        prev = (r) => inY(r) && r.month >= pStart && (r.month < capMonth - 3 || (r.month === capMonth - 3 && r.part === 1));
      } else {
        cur = (r) => inY(r) && r.month >= 10; // d = Dec 31: Q4 against Q3 (EDATE(Dec 31, -3) = Sep 30)
        prev = (r) => inY(r) && r.month >= 7 && r.month <= 9;
      }
      q = { cur: pack(asv.filter(cur), aso.filter(cur)), prev: pack(asv.filter(prev), aso.filter(prev)) };
    }
    const months = groupBy(sv, "month", { n: net }).sort((a, b) => a.key - b.key);
    return { Y, now: pack(sv, so), py: pack(psv, pso), q, spark: months.map((m) => m.n) };
  }

  function salesKpi(id, title, key, show, delta, primary) {
    return {
      id, title,
      compute(get) {
        const v = salesView(get);
        const y = delta(v.now[key], v.py[key]);
        const q = v.q ? delta(v.q.cur[key], v.q.prev[key]) : null;
        const isPts = delta === pts;
        const qNote = v.q ? (isPts ? ptsTxt(q) : pctTxt(q)) : "—";
        return {
          raw: { value: v.now[key], yoy: y, qoq: q },
          html: card(title, show(v.now[key]), `Year ${v.Y}`, v.spark, [
            ["YoY · prior year", isPts ? ptsTxt(y) : pctTxt(y), y, true],
            [v.q ? "QoQ · prior quarter" : "QoQ · needs whole quarters (clear the month filter)", qNote, q, true],
          ], primary),
        };
      },
    };
  }

  const sales = {
    filters: salesFilters,
    kpis: [
      salesKpi("k_net", "Net sales", "net", (v) => fmt.money(v), change, true),
      salesKpi("k_margin", "Gross margin", "margin", (v) => fmt.pct(v), pts),
      salesKpi("k_orders", "Orders", "orders", (v) => fmt.compact(v), change),
      salesKpi("k_aov", "Average order value", "aov", (v) => fmt.money(v), change),
    ],
    charts: [
      {
        id: "c_month", kind: "column", cross: "month",
        build(get) {
          const st = get.state, Y = one(st.year);
          const cur = groupBy(get("sv"), "month", { n: net });
          let pyRows = get("sv", { year: new Set([Y - 1]) });
          if (Y === capYear) pyRows = pyRows.filter(capped);
          const py = groupBy(pyRows, "month", { n: net });
          const months = [...new Set([...cur, ...py].map((x) => x.key))].sort((a, b) => a - b);
          const at = (g, m) => (g.find((x) => x.key === m) || {}).n ?? null;
          return { categories: months, catLabel: (m) => MONTHS[m - 1], fmt: fmt.money,
                   tooltipExtra: (m) => { const c = at(cur, m), p = at(py, m); return c != null && p ? `vs prior year ${pctTxt(change(c, p))}` : ""; },
                   series: [{ name: "Net sales", color: "accent", data: months.map((m) => at(cur, m)) },
                            { name: "Prior year", color: "mutedbar", data: months.map((m) => at(py, m)) }] };
        },
      },
      ...[["c_cat", "category"], ["c_country", "country"], ["c_continent", "continent"]].map(([id, col]) => ({
        id, kind: "hbar", cross: col,
        build(get) {
          const rs = get("sv"), total = net(rs);
          const g = groupBy(rs, col, { n: net, m: margin }).filter((x) => x.n).sort((a, b) => b.n - a.n);
          return { categories: g.map((x) => x.key), fmt: fmt.money, labels: true,
                   tooltipExtra: (k) => { const x = g.find((y) => y.key === k); return `${fmt.pct(x.n / total)} of net sales · margin ${fmt.pct(x.m)}`; },
                   series: [{ name: "Net sales", color: "accent", data: g.map((x) => x.n) }] };
        },
      })),
      {
        id: "c_age", kind: "column", cross: "age",
        build(get) {
          const g = groupBy(get("sv"), "age", { n: net });
          const cats = AGE.filter((a) => g.some((x) => x.key === a && x.n));
          return { categories: cats, fmt: fmt.money, labels: true,
                   series: [{ name: "Net sales", color: "accent", data: cats.map((a) => g.find((x) => x.key === a).n) }] };
        },
      },
      {
        id: "c_member", kind: "hbar", cross: "member",
        build(get) {
          const rs = get("sv"), total = net(rs);
          const g = groupBy(rs, "member", { n: net });
          const cats = [1, 0].filter((k) => g.some((x) => x.key === k));
          return { categories: cats, catLabel: (k) => (k ? "Member" : "Not a member"), fmt: fmt.money, labels: true,
                   tooltipExtra: (k) => `${fmt.pct(g.find((x) => x.key === k).n / total)} of net sales`,
                   series: [{ name: "Net sales", color: "accent", colors: cats.map((k) => (k ? "accent" : "mutedbar")), data: cats.map((k) => g.find((x) => x.key === k).n) }] };
        },
      },
    ],
    blocks: [
      {
        id: "b_top",
        render(get) {
          const st = get.state, scope = one(st.category) || "ALL";
          const rs = get("tp", { category: null }).filter((r) => r.scope === scope).sort((a, b) => b.net - a.net);
          const top = Math.max(...rs.map((r) => r.net), 1);
          return `<div class="tablewrap"><table><thead><tr><th>Product</th><th>Category</th><th>Net sales</th><th>Units</th><th>Gross margin</th></tr></thead><tbody>
            ${rs.map((r) => `<tr><td>${r.product}</td><td>${r.category}</td><td class="bar"><i style="width:${((r.net / top) * 100).toFixed(1)}%"></i><span>${fmt.money(r.net)}</span></td><td>${fmt.int(r.units)}</td><td>${fmt.pct(r.margin)}</td></tr>`).join("")}
            </tbody></table></div>`;
        },
      },
    ],
  };

  // ── customers & loyalty (2024, as in the report) ──
  const loyaltyFilters = [
    { id: "country", label: "Store country", col: "country", datasets: ["lv", "lc"] },
    { id: "continent", label: "Continent", col: "continent", datasets: ["lv", "lc", "lm"] },
    { id: "age", label: "Age band", col: "age", datasets: ["lv", "lc", "lm"], values: AGE },
    { id: "ccountry", label: "Customer country", col: "ccountry", datasets: ["lv"], scope: ["k_msales", "k_share", "c_lmonth", "c_ccountry"] },
  ];
  const memberNet = (rs) => sum(rs, (r) => (r.member ? r.net : 0));
  const share = (rs) => ratio(memberNet(rs), net(rs));
  const inPart = (p) => (r) => r.part === p;
  const distinct = (rs) => new Set(rs.map((r) => r.cust)).size;
  const loyalty = {
    filters: loyaltyFilters,
    kpis: [
      {
        id: "k_share", title: "Member share of sales",
        compute(get) {
          const rs = get("lv"), q = pts(share(rs.filter(inPart("C"))), share(rs.filter(inPart("A"))));
          const spark = groupBy(rs, "month", { s: share }).sort((a, b) => a.key - b.key).map((x) => x.s);
          return { raw: { value: share(rs), qoq: q }, html: card("Member share of sales", fmt.pct(share(rs)), "of net sales, by order date", spark,
                   [["YoY · prior year", "—", null], ["QoQ · prior quarter", ptsTxt(q), q, true]], true) };
        },
      },
      {
        id: "k_members", title: "Loyalty members",
        compute(get) {
          const rs = get("lm"), n = rs.length, fresh = sum(rs, (r) => r.is_new);
          return { raw: { value: n, fresh }, html: card("Loyalty members", fmt.int(n), `${fmt.int(fresh)} new people (entity resolution)`, null,
                   [["YoY · prior year", "—", null], ["QoQ · prior quarter", "—", null]]) };
        },
      },
      {
        id: "k_msales", title: "Member net sales",
        compute(get) {
          const rs = get("lv"), q = change(memberNet(rs.filter(inPart("C"))), memberNet(rs.filter(inPart("A"))));
          const spark = groupBy(rs, "month", { s: memberNet }).sort((a, b) => a.key - b.key).map((x) => x.s);
          return { raw: { value: memberNet(rs), qoq: q }, html: card("Member net sales", fmt.money(memberNet(rs)), "after enrollment, 2024", spark,
                   [["YoY · prior year", "—", null], ["QoQ · prior quarter", pctTxt(q), q, true]]) };
        },
      },
      {
        id: "k_cust", title: "Customers who bought",
        compute(get) {
          const rs = get("lc"), now = rs.filter((r) => r.part !== "D");
          const v = distinct(now), y = change(v, distinct(rs.filter(inPart("D"))));
          const q = change(distinct(rs.filter(inPart("C"))), distinct(rs.filter(inPart("A"))));
          return { raw: { value: v, yoy: y, qoq: q }, html: card("Customers who bought", fmt.compact(v), "Year 2024", null,
                   [["YoY · prior year", pctTxt(y), y, true], ["QoQ · prior quarter", pctTxt(q), q, true]]) };
        },
      },
    ],
    charts: [
      {
        id: "c_lmonth", kind: "column",
        build(get) {
          const g = groupBy(get("lv"), "month", { s: share }).sort((a, b) => a.key - b.key);
          return { categories: g.map((x) => x.key), catLabel: (m) => MONTHS[m - 1], fmt: (v) => fmt.pct(v), labels: true,
                   series: [{ name: "Member share of net sales", color: "accent", data: g.map((x) => x.s) }] };
        },
      },
      {
        id: "c_cont", kind: "hbar", cross: "continent",
        build(get) {
          const now = get("lc").filter((r) => r.part !== "D");
          const g = groupBy(now, "continent", { n: distinct }).filter((x) => x.key !== "Unknown").sort((a, b) => b.n - a.n);
          return { categories: g.map((x) => x.key), fmt: fmt.compact, labels: true,
                   series: [{ name: "Customers who bought", color: "accent", data: g.map((x) => x.n) }] };
        },
      },
      {
        id: "c_lage", kind: "column", cross: "age",
        build(get) {
          const now = get("lc").filter((r) => r.part !== "D");
          const g = groupBy(now, "age", { n: distinct });
          const cats = AGE.filter((a) => g.some((x) => x.key === a));
          return { categories: cats, fmt: fmt.compact, labels: true,
                   series: [{ name: "Customers who bought", color: "accent", data: cats.map((a) => g.find((x) => x.key === a).n) }] };
        },
      },
      {
        id: "c_ccountry", kind: "hbar", cross: "ccountry",
        build(get) {
          const g = groupBy(get("lv"), "ccountry", { n: memberNet }).filter((x) => x.n && x.key !== "Unknown").sort((a, b) => b.n - a.n).slice(0, 8);
          return { categories: g.map((x) => x.key), fmt: fmt.money, labels: true,
                   series: [{ name: "Member net sales", color: "accent", data: g.map((x) => x.n) }] };
        },
      },
    ],
    blocks: [{ id: "b_versions", render: () => S.versions_html }],
  };

  // ── reviews ──
  const lastReview = S.last_review;
  const daysIn = (y, m) => new Date(Date.UTC(y, m, 0)).getUTCDate();
  const iso = (y, m, d) => `${y}-${String(m).padStart(2, "0")}-${String(d).padStart(2, "0")}`;
  function edate(s, k) {
    let [y, m, d] = s.split("-").map(Number);
    m += k;
    while (m < 1) { m += 12; y -= 1; }
    return iso(y, m, Math.min(d, daysIn(y, m)));
  }
  /* The model's QoQ: d = min(last selected date, last review date); quarter to date against the same span
   * three months earlier, with the date filter removed and every other filter kept. */
  function reviewQuarters(get, ds) {
    const st = get.state, all = get(ds, { month: null });
    let d = lastReview;
    if (st.month.size) {
      const m = Math.max(...st.month), y = Number(lastReview.slice(0, 4));
      const end = iso(y, m, daysIn(y, m));
      d = end < d ? end : d;
    }
    const [y, m] = d.split("-").map(Number);
    const qs = iso(y, Math.floor((m - 1) / 3) * 3 + 1, 1);
    const ps = edate(qs, -3), pe = edate(d, -3);
    return { cur: all.filter((r) => r.date >= qs && r.date <= d), prev: all.filter((r) => r.date >= ps && r.date <= pe) };
  }
  const avgRating = (rs) => ratio(sum(rs, (r) => r.rating), rs.length);
  const negShare = (rs) => ratio(sum(rs, (r) => (r.sentiment === "negative" ? 1 : 0)), rs.length);
  const prodMatch = (rs) => ratio(sum(rs, (r) => r.pm), rs.length);
  const ordMatch = (rs) => ratio(sum(rs, (r) => r.om), rs.length);
  const weekly = (rs, f) => groupBy(rs, "week", { v: f }).sort((a, b) => (a.key < b.key ? -1 : 1)).map((x) => x.v);
  const reviews = {
    filters: [
      { id: "language", label: "Language", col: "language", datasets: ["rev", "asp"] },
      { id: "rating", label: "Rating", col: "rating", datasets: ["rev", "asp"], values: [1, 2, 3, 4, 5], labels: { 1: "1★", 2: "2★", 3: "3★", 4: "4★", 5: "5★" } },
      { id: "month", label: "Month", col: "month", datasets: ["rev", "asp"], values: S.review_months, labels: monthLabels },
      { id: "method", label: "Linkage", col: "method", datasets: ["rev", "asp"] },
      // aspects and product categories live on the aspect mentions, so they filter the aspect visuals only
      { id: "aspect", label: "Aspect", col: "aspect", datasets: ["asp"] },
      { id: "category", label: "Product category", col: "category", datasets: ["asp"] },
    ],
    kpis: [
      {
        id: "k_rating", title: "Average rating",
        compute(get) {
          const rs = get("rev"), q = reviewQuarters(get, "rev"), x = change(avgRating(q.cur), avgRating(q.prev));
          return { raw: { value: avgRating(rs), qoq: x }, html: card("Average rating", avgRating(rs) == null ? "—" : avgRating(rs).toFixed(2), "stars, out of 5",
                   weekly(rs, avgRating), [["YoY · prior year", "—", null], ["QoQ · prior quarter", pctTxt(x), x, true]], true) };
        },
      },
      {
        id: "k_neg", title: "Negative mention share",
        compute(get) {
          const rs = get("asp"), q = reviewQuarters(get, "asp"), x = pts(negShare(q.cur), negShare(q.prev));
          return { raw: { value: negShare(rs), qoq: x }, html: card("Negative mention share", fmt.pct(negShare(rs)),
                   `${fmt.pct(negShare(rs), 0)} of aspect mentions negative`, weekly(rs, negShare),
                   [["YoY · prior year", "—", null], ["QoQ · prior quarter", ptsTxt(x), x, false]]) };
        },
      },
      {
        id: "k_reviews", title: "Reviews",
        compute(get) {
          const rs = get("rev"), q = reviewQuarters(get, "rev"), x = change(q.cur.length, q.prev.length);
          return { raw: { value: rs.length, qoq: x }, html: card("Reviews", fmt.int(rs.length), S.review_period, weekly(rs, (g) => g.length),
                   [["YoY · prior year", "—", null], ["QoQ · prior quarter", pctTxt(x), x, true]]) };
        },
      },
      {
        id: "k_match", title: "Tied to one product",
        compute(get) {
          const rs = get("rev"), q = reviewQuarters(get, "rev"), x = pts(prodMatch(q.cur), prodMatch(q.prev));
          return { raw: { value: prodMatch(rs), qoq: x }, html: card("Tied to one product", fmt.pct(prodMatch(rs)),
                   `${fmt.pct(ordMatch(rs))} tied to their order`, weekly(rs, prodMatch),
                   [["YoY · prior year", "—", null], ["QoQ · prior quarter", ptsTxt(x), x, true]]) };
        },
      },
    ],
    charts: [
      {
        id: "c_aspect", kind: "hbar", cross: "aspect",
        build(get) {
          const g = groupBy(get("asp"), "aspect", { p: (rs) => sum(rs, (r) => (r.sentiment === "positive" ? 1 : 0)),
                                                     n: (rs) => sum(rs, (r) => (r.sentiment === "negative" ? 1 : 0)) })
            .sort((a, b) => (a.key < b.key ? -1 : 1));
          return { categories: g.map((x) => x.key), fmt: fmt.int, stack: true,
                   tooltipExtra: (k) => { const x = g.find((y) => y.key === k); return `${fmt.pct(x.n / (x.p + x.n))} negative`; },
                   series: [{ name: "Positive mentions", color: "accent", data: g.map((x) => x.p) },
                            { name: "Negative mentions", color: "red", data: g.map((x) => x.n) }] };
        },
      },
      {
        id: "c_rating", kind: "column", cross: "rating",
        build(get) {
          const g = groupBy(get("rev"), "rating", { n: (rs) => rs.length }).sort((a, b) => a.key - b.key);
          const total = sum(g, (x) => x.n);
          return { categories: g.map((x) => x.key), catLabel: (k) => `${k}★`, fmt: fmt.int, labels: true,
                   tooltipExtra: (k) => `${fmt.pct(g.find((x) => x.key === k).n / total)} of reviews`,
                   series: [{ name: "Reviews", color: "accent", data: g.map((x) => x.n) }] };
        },
      },
      {
        id: "c_negcat", kind: "hbar", cross: "category",
        build(get) {
          const g = groupBy(get("asp").filter((r) => r.category !== "Unknown"), "category",
                            { n: (rs) => sum(rs, (r) => (r.sentiment === "negative" ? 1 : 0)), t: (rs) => rs.length })
            .filter((x) => x.n).sort((a, b) => b.n - a.n).slice(0, 8);
          return { categories: g.map((x) => x.key), fmt: fmt.int, labels: true,
                   tooltipExtra: (k) => { const x = g.find((y) => y.key === k); return `${fmt.pct(x.n / x.t)} of this category's mentions`; },
                   series: [{ name: "Negative mentions", color: "red", data: g.map((x) => x.n) }] };
        },
      },
      {
        id: "c_method", kind: "hbar", cross: "method",
        build(get) {
          const g = groupBy(get("rev"), "method", { n: (rs) => rs.length }).sort((a, b) => b.n - a.n);
          return { categories: g.map((x) => x.key), catLabel: (k) => k.replaceAll("_", " "), fmt: fmt.int, labels: true,
                   series: [{ name: "Reviews", color: "accent", data: g.map((x) => x.n) }] };
        },
      },
    ],
    blocks: [
      {
        id: "b_heat",
        render(get) {
          const rs = get("asp");
          const aspects = [...new Set(rs.map((r) => r.aspect))].sort();
          const langs = [...new Set(rs.map((r) => r.language))].sort();
          const ns = (xs) => (xs.length ? sum(xs, (r) => r.score) / xs.length : null);
          const cells = aspects.map((a) => langs.map((l) => ns(rs.filter((r) => r.aspect === a && r.language === l))));
          const vals = cells.flat().filter((v) => v != null);
          const lo = Math.min(...vals), hi = Math.max(...vals);
          const cell = (v) => (v == null ? "<td>—</td>" : `<td class="hc" style="--a:${(0.15 + 0.75 * (hi === lo ? 0.5 : (v - lo) / (hi - lo))).toFixed(2)}">${v >= 0 ? "+" : ""}${v.toFixed(2)}</td>`);
          const tot = (v) => `<td><b>${v == null ? "—" : (v >= 0 ? "+" : "") + v.toFixed(2)}</b></td>`;
          return `<div class="tablewrap"><table class="heat"><thead><tr><th>Aspect</th>${langs.map((l) => `<th>${l}</th>`).join("")}<th>Total</th></tr></thead><tbody>
            ${aspects.map((a, i) => `<tr><td>${a}</td>${cells[i].map(cell).join("")}${tot(ns(rs.filter((r) => r.aspect === a)))}</tr>`).join("")}
            <tr><td><b>Total</b></td>${langs.map((l) => tot(ns(rs.filter((r) => r.language === l)))).join("")}${tot(ns(rs))}</tr></tbody></table></div>`;
        },
      },
    ],
  };

  // ── forecast ──
  const wape = (rs, k) => ratio(sum(rs, (r) => Math.abs(r.actual - r[k])), sum(rs, (r) => r.actual));
  const forecast = {
    filters: [
      { id: "region", label: "Store region", col: "region", datasets: ["bt", "fc"] },
      { id: "category", label: "Category", col: "category", datasets: ["bt", "fc"] },
    ],
    kpis: [
      { id: "k_wape", title: "Forecast error · LightGBM",
        compute(get) { const v = wape(get("bt"), "lgbm");
          return { raw: { value: v }, html: card("Forecast error · LightGBM", fmt.pct(v), S.holdout_label, null, [["YoY · prior year", "—", null], ["QoQ · prior quarter", "—", null]], true) }; } },
      { id: "k_red", title: "Error removed",
        compute(get) { const rs = get("bt"), v = (wape(rs, "naive") - wape(rs, "lgbm")) * 100;
          return { raw: { value: v }, html: card("Error removed", `${v.toFixed(1)} pts`, `${v.toFixed(1)} pts lower than seasonal naive`, null, [["YoY · prior year", "—", null], ["QoQ · prior quarter", "—", null]]) }; } },
      { id: "k_naive", title: "Seasonal naive error",
        compute(get) { const v = wape(get("bt"), "naive");
          return { raw: { value: v }, html: card("Seasonal naive error", fmt.pct(v), S.naive_label, null, [["YoY · prior year", "—", null], ["QoQ · prior quarter", "—", null]]) }; } },
      { id: "k_units", title: "Units, next 8 weeks",
        compute(get) {
          const rs = get("fc"), u = sum(rs, (r) => r.units), y = change(u, sum(rs, (r) => r.naive));
          const spark = groupBy(rs, "week", { u: (g) => sum(g, (r) => r.units) }).sort((a, b) => (a.key < b.key ? -1 : 1)).map((x) => x.u);
          return { raw: { value: u, yoy: y }, html: card("Units, next 8 weeks", fmt.compact(u), S.forecast_window, spark,
                   [["YoY · same weeks", pctTxt(y), y, true], ["QoQ · prior quarter", "—", null]]) };
        },
      },
    ],
    charts: [
      {
        id: "c_bt", kind: "line",
        build(get) {
          const g = groupBy(get("bt"), "week", { a: (rs) => sum(rs, (r) => r.actual), l: (rs) => sum(rs, (r) => r.lgbm), n: (rs) => sum(rs, (r) => r.naive) })
            .sort((a, b) => (a.key < b.key ? -1 : 1));
          const label = (w) => `${MONTHS[Number(w.slice(5, 7)) - 1]} ${Number(w.slice(8, 10))}, ${w.slice(0, 4)}`;
          return { categories: g.map((x) => x.key), catLabel: label, fmt: fmt.compact,
                   series: [{ name: "Actual", color: "actual", data: g.map((x) => x.a) },
                            { name: "LightGBM", color: "accent", data: g.map((x) => x.l) },
                            { name: "Seasonal naive", color: "mutedbar", data: g.map((x) => x.n) }] };
        },
      },
      ...[["c_region", "region"], ["c_fcat", "category"]].map(([id, col]) => ({
        id, kind: "hbar", cross: col,
        build(get) {
          const g = groupBy(get("bt"), col, { l: (rs) => wape(rs, "lgbm"), n: (rs) => wape(rs, "naive") }).sort((a, b) => (a.key < b.key ? -1 : 1));
          return { categories: g.map((x) => x.key), fmt: (v) => fmt.pct(v), labels: true,
                   series: [{ name: "LightGBM", color: "accent", data: g.map((x) => x.l) },
                            { name: "Seasonal naive", color: "mutedbar", data: g.map((x) => x.n) }] };
        },
      })),
      {
        id: "c_next", kind: "column",
        build(get) {
          const g = groupBy(get("fc"), "week", { u: (rs) => sum(rs, (r) => r.units), n: (rs) => sum(rs, (r) => r.naive) })
            .sort((a, b) => (a.key < b.key ? -1 : 1));
          return { categories: g.map((x) => x.key), catLabel: (w) => `${MONTHS[Number(w.slice(5, 7)) - 1]} ${Number(w.slice(8, 10))}`, fmt: fmt.compact, labels: true,
                   tooltipExtra: (w) => { const x = g.find((y) => y.key === w); return `same week last year ${fmt.compact(x.n)}`; },
                   series: [{ name: "Forecast units", color: "accent", data: g.map((x) => x.u) }] };
        },
      },
    ],
  };

  return { pages: { sales, loyalty, reviews, forecast } };
}
if (typeof module !== "undefined") module.exports = { makeSpec };
