# Wiki Site Product Requirements

## Purpose

The wiki is the repository's source of truth for architecture and
specifications, but on GitHub it reads as a file browser: there is no site
navigation, no search and no page outline. This tool publishes the root
[README](../../../README.md) and the whole `wiki/` tree as a fast, static,
Docusaurus-style HTML site on GitHub Pages, rebuilt from `main` on every push,
and refuses a pull request that would publish a broken link or an unlisted
page.

## User outcomes

A reader of `https://amichai-bd.github.io/nand2anything/`:

1. lands on the root README and moves between top-level tabs: Home, Project,
   Specs, Tools, BKM, Showcase, Perf and Presentations;
2. browses each tab with a collapsible sidebar that follows the `wiki/`
   folder structure, sees an "On this page" outline that follows the scroll,
   and searches page titles and headings from any page;
3. sees highlighted code blocks, tables, heading anchors that match GitHub's,
   images and GIFs, in light or dark mode (following the OS, with a remembered
   manual toggle), at desktop or phone width;
4. opens the standalone HTML pages (presentations and RTL diagrams) full
   screen, and keeps the existing
   [n2l performance dashboard](https://amichai-bd.github.io/nand2anything/n2l-perf/)
   at its URL;
5. follows a link into code (`src/`, `tools/`, `cfg/`, `.agents/`, ...) to the
   file on GitHub at the commit the site was built from.

A maintainer:

1. builds the site locally with one command in seconds, and previews it from
   `file://` or any static file server;
2. gets a failing pull request check, with a message naming the file, when a
   change breaks a link, an anchor or an asset, adds a wiki page without
   listing it in the nav file, or leaves a nav entry pointing at nothing.

## Requirements

- One Python generator using only `markdown-it-py` and `pygments`; no Node,
  npm or site framework, and no external CDN at view time.
- The same tree and commit build the same bytes.
- Navigation is explicit in [`cfg/wiki_nav.json`](../../../cfg/wiki_nav.json);
  every published page appears in it exactly once.
- Deployment runs on the repository's self-hosted runners and is independent
  of the required `ci-gate` check.

## Exclusions

Full-text search, "edit on GitHub" links, last-updated dates, versioned docs,
a custom domain and PR preview deployments. The site does not restructure
wiki content and does not own the n2l performance dashboard, which its own
generator writes under `docs/n2l-perf/`. The repository is private while
Pages is public: the owner chose to publish the whole wiki, and links into
code show GitHub's 404 to readers without repository access.
