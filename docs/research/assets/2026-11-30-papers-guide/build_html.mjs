import { readFileSync, writeFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

import { JSDOM } from '../../../../web/node_modules/jsdom/lib/api.js';
import katex from '../../../../web/node_modules/katex/dist/katex.mjs';
import React from '../../../../web/node_modules/react/index.js';
import { renderToStaticMarkup } from '../../../../web/node_modules/react-dom/server.node.js';
import ReactMarkdown from '../../../../web/node_modules/react-markdown/index.js';
import remarkGfm from '../../../../web/node_modules/remark-gfm/index.js';

const here = dirname(fileURLToPath(import.meta.url));
const research = resolve(here, '../..');
const readme = resolve(research, '2026-11-30-papers-research-and-backtest-guide.md');
const output = resolve(research, '2026-11-30-papers-learning-guide.html');

const stylesheet = String.raw`
:root {
  color-scheme: light dark;
  --bg:#f2f6f6;--paper:#fff;--ink:#152c3a;--muted:#405b68;--line:#d3e0e4;
  --accent:#00665f;--soft:#e4f3ef;--sand:#f7ecde;--focus:#976114;--code:#eaf0f4;
}
@media (prefers-color-scheme:dark) { :root {
  --bg:#101a24;--paper:#182735;--ink:#e6eff4;--muted:#adbfcb;--line:#384d5a;
  --accent:#7cddc8;--soft:#1d3b3a;--sand:#443523;--focus:#f4bd6a;--code:#223747;
} }
* { box-sizing:border-box }
html { scroll-padding-top:4.5rem }
body { margin:0;background:var(--bg);color:var(--ink);font:1rem/1.8 -apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei","Segoe UI",sans-serif }
a { color:var(--accent);text-underline-offset:.18em }
button,summary { cursor:pointer }
button { font:inherit;color:inherit }
:focus-visible { outline:2px solid var(--focus);outline-offset:3px }
[hidden] { display:none!important }
.skip { position:fixed;left:1rem;top:.5rem;z-index:5;transform:translateY(-150%);padding:.5rem 1rem;background:var(--paper) }
.skip:focus { transform:none }
.topbar { position:sticky;top:0;z-index:3;background:var(--paper);border-bottom:1px solid var(--line) }
.top-inner { max-width:90rem;margin:auto;padding:.45rem clamp(.75rem,3vw,2rem);display:flex;align-items:center;gap:.75rem;min-height:3rem }
.brand { font-size:.84rem;font-weight:750;color:var(--muted);text-decoration:none }
.progress { height:.25rem;width:100%;display:block;appearance:none;border:0;background:var(--line);color:var(--accent) }
.progress::-webkit-progress-bar { background:var(--line) }
.progress::-webkit-progress-value { background:var(--accent) }
.progress::-moz-progress-bar { background:var(--accent) }
.layout { max-width:90rem;margin:auto;display:grid;grid-template-columns:minmax(12rem,15rem) minmax(0,1fr);gap:clamp(1rem,3vw,2.5rem);padding:2rem clamp(.75rem,3vw,2rem) 4rem }
.sidebar { position:sticky;top:4.25rem;max-height:calc(100vh - 5.5rem);overflow:auto;align-self:start;scrollbar-width:thin }
.nav-title { margin:0 0 .45rem;font-size:.87rem;font-weight:800 }
.toc ul { list-style:none;padding:0;margin:0 }
.toc ul ul { margin:0 0 .28rem .75rem;border-left:1px solid var(--line);padding-left:.22rem }
.toc a { display:block;font-size:.83rem;line-height:1.42;padding:.28rem .45rem;border-radius:.25rem;text-decoration:none;color:var(--muted) }
.toc > ul > li > a { font-weight:700;color:var(--ink) }
.toc a[aria-current] { background:var(--soft);color:var(--accent);font-weight:750 }
.toc a:hover { text-decoration:underline }
.mobile-nav { display:none }
main { min-width:0 }
.lead { border-top:5px solid var(--accent);background:var(--paper);border-radius:.5rem;padding:clamp(1rem,4vw,2.5rem);margin-bottom:1rem }
h1,h2,h3 { margin:0;line-height:1.35;letter-spacing:-.01em }
h1 { font:750 clamp(1.8rem,3.8vw,3.2rem)/1.23 "Songti SC","Noto Serif CJK SC",Georgia,serif }
h2 { font-size:clamp(1.36rem,2.5vw,1.95rem);margin:0 0 .85rem }
h3 { font-size:clamp(1.08rem,1.7vw,1.36rem);margin:0 0 .8rem }
p { margin:.7rem 0;overflow-wrap:anywhere }
.lead p:first-of-type { color:var(--muted) }
.learning { background:var(--paper);border:1px solid var(--line);border-radius:.5rem;padding:clamp(.9rem,2vw,1.35rem);margin:1rem 0 2rem }
.learning h2 { font-size:1.15rem }
.filters { display:flex;flex-wrap:wrap;gap:.4rem;margin:.85rem 0 }
.filters button { border:1px solid var(--line);background:var(--paper);border-radius:.33rem;padding:.25rem .65rem;font-size:.83rem }
.filters button[aria-pressed=true] { background:var(--soft);border-color:var(--accent);color:var(--accent);font-weight:700 }
.paths,.glossary-grid { display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,13rem),1fr));gap:.65rem }
.path,.term { border:1px solid var(--line);border-radius:.4rem;padding:.65rem .8rem;background:var(--bg) }
.path a { font-weight:750 }
.path p,.term dd { font-size:.9rem;color:var(--muted);margin:.2rem 0 0 }
.term dt { font-weight:750 }
.chapter { margin-top:2.4rem }
.chapter>h2 { padding-bottom:.7rem;border-bottom:2px solid var(--line) }
.chapter>p { margin:1rem 0 }
.topic { padding:clamp(.85rem,2.5vw,1.6rem);margin:1.15rem 0;border:1px solid var(--line);border-radius:.55rem;background:var(--paper);min-width:0 }
.topic>h3 { color:var(--accent) }
.topic.paper-note { border-top:3px solid var(--accent) }
.topic .method { border-left:3px solid var(--accent);padding:.45rem .8rem;background:var(--soft) }
.topic .result { border-left:3px solid var(--focus);padding:.45rem .8rem;background:var(--sand) }
.source-note { border-left:3px solid var(--line);padding:.45rem .8rem;background:var(--bg);font-size:.92rem;border-radius:.25rem;color:var(--muted) }
.source-note strong { color:var(--ink) }
.example { padding:.5rem .8rem;background:var(--bg);border:1px solid var(--line);border-radius:.35rem;margin:.85rem 0 }
.example summary { font-weight:700;color:var(--accent) }
.example p { margin:.35rem 0 }
.math-block { display:block;max-width:100%;overflow-x:auto;text-align:center;background:var(--bg);border-radius:.35rem;padding:.75rem .45rem;margin:.7rem 0 }
.math-block math { font-size:1.08em;min-width:max-content;margin-inline:auto }
.math-inline { font-size:1.02em }
.table-scroll { max-width:100%;overflow-x:auto;margin:.8rem 0;border:1px solid var(--line);border-radius:.35rem }
table { border-collapse:collapse;width:100%;font-size:.89rem }
th,td { padding:.5rem .7rem;text-align:left;vertical-align:top;border-bottom:1px solid var(--line) }
th { background:var(--soft);white-space:nowrap }
td:first-child { min-width:6rem;font-weight:650 }
tr:last-child td { border-bottom:0 }
code { background:var(--code);padding:.12em .3em;border-radius:.22rem;font-size:.9em }
pre { overflow:auto;padding:.75rem;background:var(--code);border-radius:.35rem }
pre code { padding:0 }
figure { margin:1rem 0;background:var(--paper);border:1px solid var(--line);border-radius:.5rem;overflow:hidden }
.figure-open { display:block;padding:0;width:100%;text-align:left;border:0;background:var(--paper);color:var(--accent) }
.figure-open img { display:block;width:100%;height:auto;background:white }
.zoom-label { display:block;text-align:right;padding:.25rem .7rem;font-size:.8rem;font-weight:700 }
figcaption { border-top:1px solid var(--line);padding:.45rem .8rem;color:var(--muted);font-size:.91rem }
figcaption p { margin:.35rem 0 }
dialog { padding:0;color:var(--ink);background:var(--paper);border:1px solid var(--line);border-radius:.5rem;width:min(96vw,100rem);max-width:none;max-height:94vh }
dialog::backdrop { background:#0a1722d6 }
.dialog-bar { display:flex;position:sticky;top:0;align-items:center;justify-content:space-between;gap:.5rem;padding:.35rem .7rem;background:var(--paper);border-bottom:1px solid var(--line);z-index:1 }
.dialog-bar button { border:1px solid var(--line);border-radius:.3rem;background:var(--bg);padding:.18rem .55rem;white-space:nowrap }
.dialog-view { overflow:auto;max-height:79vh;background:white }
.dialog-view img { width:100%;height:auto;display:block }
.dialog-view.zoomed img { width:max(180%,1100px);max-width:none }
@media (max-width:55rem) {
  .sidebar { display:none }
  .layout { display:block;padding-top:.8rem }
  .top-inner { justify-content:space-between }
  .mobile-nav { display:block }
  .mobile-nav summary { padding:.13rem .4rem;color:var(--accent);font-weight:750 }
  .mobile-nav .toc { position:absolute;inset:3rem 0 auto;max-height:65vh;overflow:auto;padding:.65rem 1rem;background:var(--paper);border-bottom:1px solid var(--line) }
}
@media print {
  .topbar,.sidebar,.filters,.zoom-label { display:none }
  .layout { display:block;padding:0 }
  .topic,figure { break-inside:avoid }
}
`;

function add(parent, name, value = '', attributes = {}) {
  const el = parent.ownerDocument.createElement(name);
  el.textContent = value;
  for (const [key, attr] of Object.entries(attributes)) el.setAttribute(key, attr);
  parent.append(el);
  return el;
}

function enhance() {
  const links = [...document.querySelectorAll('.toc a')];
  const headings = [...document.querySelectorAll('main h2[id], main h3[id]')];
  const meter = document.querySelector('.progress');
  const topbar = document.querySelector('.topbar');
  const mobileNav = document.querySelector('.mobile-nav');
  let updateQueued = false;

  function update() {
    updateQueued = false;
    const height = document.documentElement.scrollHeight - window.innerHeight;
    meter.value = height > 0 ? Math.round(100 * window.scrollY / height) : 0;
    const latest = headings.findLast(heading => heading.getBoundingClientRect().top < topbar.offsetHeight + 32);
    for (const link of links) {
      if (latest && link.hash === '#' + latest.id) link.setAttribute('aria-current', 'location');
      else link.removeAttribute('aria-current');
    }
  }

  function queueUpdate() {
    if (updateQueued) return;
    updateQueued = true;
    requestAnimationFrame(update);
  }

  for (const ev of ['scroll', 'resize', 'hashchange', 'load']) {
    window.addEventListener(ev, queueUpdate, { passive: true });
  }
  document.addEventListener('toggle', queueUpdate, true);
  mobileNav.addEventListener('click', event => {
    if (event.target.closest('a')) mobileNav.open = false;
  });
  document.querySelector('.filters').addEventListener('click', event => {
    const choice = event.target.closest('[data-filter]');
    if (!choice) return;
    for (const button of document.querySelectorAll('[data-filter]')) {
      button.setAttribute('aria-pressed', String(button === choice));
    }
    for (const path of document.querySelectorAll('[data-track]')) {
      path.hidden = choice.dataset.filter !== 'all' && choice.dataset.filter !== path.dataset.track;
    }
    queueUpdate();
  });

  const dialog = document.querySelector('dialog');
  const view = dialog.querySelector('.dialog-view');
  const zoom = dialog.querySelector('[data-zoom]');
  const image = view.querySelector('img');
  dialog.querySelector('[autofocus]').addEventListener('click', () => dialog.close());
  document.addEventListener('click', event => {
    const figure = event.target.closest('.figure-open');
    if (!figure) return;
    const preview = figure.querySelector('img');
    image.src = preview.src;
    image.alt = preview.alt;
    dialog.querySelector('#image-title').textContent = preview.alt;
    view.classList.remove('zoomed');
    zoom.setAttribute('aria-pressed', 'false');
    zoom.textContent = '放大细节';
    dialog.showModal();
    view.scrollTo(0, 0);
  });
  zoom.addEventListener('click', () => {
    const enlarged = view.classList.toggle('zoomed');
    zoom.setAttribute('aria-pressed', String(enlarged));
    zoom.textContent = enlarged ? '适合窗口' : '放大细节';
  });
  dialog.addEventListener('click', event => {
    if (event.target === dialog) dialog.close();
  });
  dialog.addEventListener('close', () => image.removeAttribute('src'));
  update();
}

const markdown = readFileSync(readme, 'utf8');
if (markdown.includes('\u00b7')) throw new Error('Markdown 包含中圆点');
const anchors = [];
const formulae = [];
const source = markdown
  .replace(/^## 目录\s*\n[\s\S]*?(?=^<a id=)/m, '')
  .replace(/^<a id="([a-z0-9-]+)"><\/a>\n\n(#{2,3}) (.+)$/gm, (_, id, hashes, heading) => {
    anchors.push({ id, depth: hashes.length, heading });
    return hashes + ' ' + heading;
  })
  .replace(/~~~[^\n]*\n[\s\S]*?^~~~$|`[^`\n]+`|\$\$\n([\s\S]+?)\n\$\$|\$([^$\n]+)\$/gm,
    (match, block, inline) => {
      if (!block && !inline) return match;
      const markup = katex.renderToString(block ?? inline, {
        displayMode: Boolean(block), output: 'mathml', throwOnError: true, strict: 'error',
      });
      const index = formulae.push({ markup, block: Boolean(block) }) - 1;
      return 'EQPLACEHOLDER' + index + 'END';
    });

let articleMarkup = renderToStaticMarkup(React.createElement(ReactMarkdown, {
  remarkPlugins: [remarkGfm], children: source,
  urlTransform: url => (/^(?:javascript|vbscript|data):/i.test(url.trim()) ? '' : url),
  components: { img: ({ node, ...props }) => React.createElement('img', { ...props, loading: 'lazy' }) },
}));
articleMarkup = articleMarkup.replace(/<p>EQPLACEHOLDER(\d+)END<\/p>|EQPLACEHOLDER(\d+)END/g,
  (_, block, inline) => {
    const { markup, block: isBlock } = formulae[Number(block ?? inline)];
    const tag = isBlock ? 'div' : 'span';
    const attributes = isBlock ? 'class="math-block" tabindex="0"' : 'class="math-inline"';
    return '<' + tag + ' ' + attributes + '>' + markup + '</' + tag + '>';
  });

const dom = new JSDOM(`<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>nofx 量化回测学习指南</title></head><body id="top">
<a class="skip" href="#main">跳到学习正文</a>
<header class="topbar"><div class="top-inner">
<a class="brand" href="#top">nofx / 量化研究学习资料</a>
<details class="mobile-nav"><summary>学习目录</summary><nav class="toc" aria-label="移动端学习目录"></nav></details>
</div><progress class="progress" value="0" max="100" aria-label="阅读进度"></progress></header>
<div class="layout">
<aside class="sidebar"><p class="nav-title">学习目录</p><nav class="toc" aria-label="完整学习目录"></nav></aside>
<main id="main"><div id="source">` + articleMarkup + `</div></main></div>
<dialog aria-labelledby="image-title"><div class="dialog-bar"><strong id="image-title"></strong>
<div><button type="button" data-zoom aria-pressed="false">放大细节</button>
<button type="button" autofocus>关闭</button></div></div>
<div class="dialog-view"><img alt=""></div></dialog></body></html>`);
const doc = dom.window.document;
add(doc.head, 'style', stylesheet);
const main = doc.querySelector('main');
const article = doc.querySelector('#source');
const headings = [...article.querySelectorAll('h2,h3')];
const mismatch = headings.findIndex((el, i) => el.textContent !== anchors[i]?.heading);
if (headings.length !== anchors.length ||
    mismatch !== -1) {
  throw new Error('正文标题与 Markdown 锚点未对应：' + JSON.stringify({
    headingCount: headings.length, anchorCount: anchors.length,
    found: headings[mismatch]?.textContent, expected: anchors[mismatch]?.heading,
  }));
}
headings.forEach((heading, index) => { heading.id = anchors[index].id; });

for (const image of article.querySelectorAll('img')) {
  const paragraph = image.parentElement;
  const caption = paragraph.nextElementSibling;
  const path = image.getAttribute('src');
  if (!/^assets\/2026-11-30-papers-guide\/fig[1-5]_[a-z0-9_]+\.png$/.test(path) ||
      caption?.tagName !== 'BLOCKQUOTE' || !caption.textContent.trimStart().startsWith('【图片说明】')) {
    throw new Error('图片或说明未匹配：' + path);
  }
  const bytes = readFileSync(resolve(research, path));
  image.src = 'data:image/png;base64,' + bytes.toString('base64');
  image.width = bytes.readUInt32BE(16);
  image.height = bytes.readUInt32BE(20);
  const figure = doc.createElement('figure');
  const button = add(figure, 'button', '', {
    type: 'button', class: 'figure-open', 'aria-label': '打开大图：' + image.alt, 'aria-haspopup': 'dialog',
  });
  button.append(image);
  add(button, 'span', '查看大图', { class: 'zoom-label', 'aria-hidden': 'true' });
  add(figure, 'figcaption').append(...caption.childNodes);
  paragraph.replaceWith(figure);
  caption.remove();
}

for (const block of article.querySelectorAll('blockquote')) {
  if (!block.textContent.trimStart().startsWith('算例')) continue;
  const details = doc.createElement('details');
  details.className = 'example';
  add(details, 'summary', '展开算例');
  details.append(...block.childNodes);
  block.replaceWith(details);
}
for (const para of article.querySelectorAll('p')) {
  const label = para.querySelector(':scope > strong')?.textContent;
  if (label === '如何防泄露测试。') para.classList.add('method');
  if (label === '实测与归因。') para.classList.add('result');
  if (label === '来源标注。' || label === '方法论延伸。') para.classList.add('source-note');
}

const glossaryTable = doc.querySelector('#glossary + table');
const glossary = doc.createElement('dl');
glossary.className = 'glossary-grid';
for (const row of glossaryTable.querySelectorAll('tbody tr')) {
  const term = add(glossary, 'div', '', { class: 'term' });
  add(term, 'dt').append(...row.cells[0].childNodes);
  add(term, 'dd').append(...row.cells[1].childNodes);
}
glossaryTable.replaceWith(glossary);
for (const table of article.querySelectorAll('table')) {
  const wrapper = doc.createElement('div');
  wrapper.className = 'table-scroll';
  wrapper.tabIndex = 0;
  wrapper.setAttribute('role', 'region');
  wrapper.setAttribute('aria-label', '可横向滚动的研究数据表');
  table.replaceWith(wrapper);
  wrapper.append(table);
}

const lead = add(main, 'div', '', { class: 'lead' });
const learning = add(main, 'section', '', { class: 'learning', 'aria-labelledby': 'learning-map' });
add(learning, 'h2', '全文知识地图 / 学习路径', { id: 'learning-map' });
const filters = add(learning, 'div', '', { class: 'filters', role: 'group', 'aria-label': '按赛道筛选学习卡' });
for (const [track, name] of [['all', '全部'], ['common', '入门与避坑'], ['llm', '加密 LLM'],
  ['crypto', '程序化加密'], ['us', '程序化美股']]) {
  add(filters, 'button', name, { type: 'button', 'data-filter': track, 'aria-pressed': String(track === 'all') });
}
const paths = add(learning, 'div', '', { class: 'paths' });
for (const [track, id, title, description] of [
  ['common', 'glossary', '3 分钟量化术语速查', '先读懂净敞口、夏普、回撤和随机对照。'],
  ['common', 'split-trap', '必看避坑 / 复权低价', '同一套交易规则，三个输入检查泄露和单位。'],
  ['llm', 'credibility', '量价警报该不该拦单', '同样的门槛，实盘和模拟队列给出相反答案。'],
  ['crypto', 'crypto-train', '训练赢家如何在样本外失效', '十二个变体、两条样本外路径与四组对照。'],
  ['crypto', 'crypto-first', '排名与叠仓', '从资金费和相位差追查表面收益。'],
  ['us', 'us-s1', '美股三个模型的压力测试', '主验证、部署否决和金融危机参照。'],
]) {
  const card = add(paths, 'div', '', { class: 'path', 'data-track': track });
  add(card, 'a', title, { href: '#' + id });
  add(card, 'p', description);
}
let chapter = lead;
let group = lead;
for (const el of [...article.children]) {
  if (el.tagName === 'H2') {
    chapter = add(main, 'section', '', { class: 'chapter', 'aria-labelledby': el.id });
    group = chapter;
  } else if (el.tagName === 'H3') {
    group = add(chapter, 'section', '', { class: 'topic', 'aria-labelledby': el.id });
  }
  group.append(el);
}
for (const card of main.querySelectorAll('.topic:has(.method)')) card.classList.add('paper-note');
article.remove();

for (const nav of doc.querySelectorAll('.toc')) {
  const top = add(nav, 'ul');
  let parentItem;
  let nested;
  for (const { depth, id, heading } of anchors) {
    if (depth === 2) {
      parentItem = add(top, 'li');
      nested = null;
      add(parentItem, 'a', heading, { href: '#' + id });
    } else {
      nested ??= add(parentItem, 'ul');
      add(add(nested, 'li'), 'a', heading, { href: '#' + id });
    }
  }
}

const script = add(doc.body, 'script');
script.textContent = '(' + enhance.toString() + ')();';
for (const link of doc.querySelectorAll('a[href]')) {
  const href = link.getAttribute('href')?.trim() ?? '';
  if (!href) {
    throw new Error('空链接 href：' + link.textContent);
  } else if (href.startsWith('#')) {
    if (!doc.getElementById(href.slice(1))) throw new Error('导航锚点缺失：' + href);
  } else if (/^https?:/i.test(href)) {
    throw new Error('离线 HTML 不应含外部 HTTP 链接：' + href);
  }
}
const html = dom.serialize();
if (html.includes('\u00b7') || formulae.length !== doc.querySelectorAll('math').length ||
    doc.querySelectorAll('figure').length !== 5 || doc.querySelectorAll('.paper-note').length !== 9) {
  throw new Error('最终 HTML 的公式、图片、研究卡片或字符验证失败');
}
writeFileSync(output, html);
console.log(output + ' / ' + formulae.length + ' 个原生 MathML / 5 张内嵌 PNG');
