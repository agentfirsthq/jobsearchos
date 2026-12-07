// One column, real text, no icons or tables: what applicant tracking systems parse reliably.
// New Computer Modern ships inside Typst, so the Docker image renders the same without system fonts.
#set page(paper: "a4", margin: 1.8cm)
// Ligatures and hyphenation would split keywords ("ﬁ", "Kuber-netes") in the extracted text.
#set text(font: "New Computer Modern", size: 11pt, lang: "en", ligatures: false, hyphenate: false)
#set par(justify: false, leading: 0.55em, spacing: 0.75em)
#set list(indent: 0.4em, body-indent: 0.5em, marker: [•])
#show link: set text(fill: rgb("#1a4fa0"))

#let plain(it) = {
  if type(it) == str { it }
  else if it == [ ] { " " }
  else if it.has("text") { it.text }
  else if it.has("children") { it.children.map(plain).join(default: "") }
  else if it.has("body") { plain(it.body) }
  else { "" }
}

#let name(body) = {
  set text(size: 20pt, weight: "bold")
  block(below: 0.45em, body)
}

#let headline(body) = {
  set text(size: 12pt)
  block(above: 0em, below: 0.45em, body)
}

#let section(body) = {
  block(
    above: 1.1em,
    below: 0.6em,
    width: 100%,
    inset: (bottom: 0.2em),
    stroke: (bottom: 0.5pt),
    text(size: 11.5pt, weight: "bold", upper(body)),
  )
}

// "Role, Company, Mar 2022 – Present": role in bold, dates pushed right on the same text line.
#let entry(body) = {
  let m = plain(body).match(regex("^(.+?),\s*(.+),\s*([^,]*\d[^,]*)$"))
  block(above: 0.9em, below: 0.5em, if m == none {
    text(weight: "bold", body)
  } else {
    let (role, company, dates) = m.captures
    text(weight: "bold", role)
    [, #company]
    h(1fr)
    dates
  })
}

__BODY__
