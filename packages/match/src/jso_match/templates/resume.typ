#set page(paper: "a4", margin: 1.8cm)
#set text(size: 11pt, lang: "en")
#set par(leading: 0.65em, spacing: 1.1em)
#show link: underline

#let name(body) = {
  set text(size: 16pt, weight: "bold")
  body
}

#let section(body) = {
  v(0.6em)
  set text(size: 12pt, weight: "bold")
  body
}

#let entry(body) = {
  v(0.3em)
  set text(weight: "bold")
  body
}

__BODY__
