// Reproduce the Hermes desktop's remote-HTML preview sanitiser exactly, then
// report what survives. Used to prove a moodboard renders in the app over a
// gateway (remote mode strips <script> and applies default-src 'none').
//
//   node sanitize_like_app.js in.html out.html
const fs = require('fs')
const { JSDOM } = require('jsdom')
const createDOMPurify = require('dompurify')

const csp =
  "default-src 'none'; base-uri 'none'; form-action 'none'; img-src data:; media-src data:; font-src data:; style-src 'unsafe-inline'"

const html = fs.readFileSync(process.argv[2], 'utf8')
const dom = new JSDOM('<!doctype html><html><body></body></html>')
const DOMPurify = createDOMPurify(dom.window)

const clean = DOMPurify.sanitize(html, {
  WHOLE_DOCUMENT: true,
  FORBID_TAGS: ['script', 'template', 'iframe', 'frame', 'object', 'embed'],
  FORBID_ATTR: ['href', 'xlink:href', 'action', 'formaction', 'target'],
})

const out = new JSDOM(clean, { contentType: 'text/html' })
const doc = out.window.document
doc.querySelectorAll('*').forEach(el => {
  for (const attr of Array.from(el.attributes)) {
    if (attr.localName === 'href' || attr.localName === 'ping') el.removeAttributeNode(attr)
  }
})
const meta = doc.createElement('meta')
meta.httpEquiv = 'Content-Security-Policy'
meta.content = csp
doc.head.prepend(meta)

const result = `<!doctype html>${doc.documentElement.outerHTML}`
fs.writeFileSync(process.argv[3], result)

const count = sel => doc.querySelectorAll(sel).length
console.log(
  JSON.stringify(
    {
      scripts: count('script'),
      styles: count('style'),
      inlineStyles: count('[style]'),
      imgsWithDataSrc: [...doc.querySelectorAll('img')].filter(i => (i.getAttribute('src') || '').startsWith('data:')).length,
      imgsTotal: count('img'),
      refs: count('.ref'),
      annots: count('.annot'),
      groups: count('.group'),
      captions: count('.cap'),
      details: count('details'),
      wires: count('#wires'),
      anyHref: count('[href]'),
      textChars: (doc.body.textContent || '').replace(/\s+/g, ' ').trim().length,
    },
    null,
    2
  )
)
