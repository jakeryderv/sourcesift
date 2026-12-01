# Changelog

Release Please maintains this file through reviewed release PRs.

## [0.11.0](https://github.com/jakeryderv/sourcesift/compare/v0.10.0...v0.11.0) (2026-12-01)


### Features

* choose the model and effort in the page, and put the chat list away ([#77](https://github.com/jakeryderv/sourcesift/issues/77)) ([1e7e12b](https://github.com/jakeryderv/sourcesift/commit/1e7e12b3a6f1d0bf265a5969ac16fd5e35e9f3eb))
* restyle the web app for reading news and answers ([#76](https://github.com/jakeryderv/sourcesift/issues/76)) ([ee57aad](https://github.com/jakeryderv/sourcesift/commit/ee57aad64fe6c46f2f3526d2e2b3f574718dec95))


### Bug Fixes

* reuse kept report text in a run and show grouped citations as chips ([#74](https://github.com/jakeryderv/sourcesift/issues/74)) ([ac764ea](https://github.com/jakeryderv/sourcesift/commit/ac764eac16ca319a3d16b21d0c4ff730c79f885c))


### Documentation

* state the effort the story evaluation ran at ([#78](https://github.com/jakeryderv/sourcesift/issues/78)) ([3e2acfe](https://github.com/jakeryderv/sourcesift/commit/3e2acfee634a4f09742a9434f2ded8dfd8a2a602))

## [0.10.0](https://github.com/jakeryderv/sourcesift/compare/v0.9.0...v0.10.0) (2026-11-30)


### ⚠ BREAKING CHANGES

* make the web app the only interface ([#71](https://github.com/jakeryderv/sourcesift/issues/71))
* trim to science news and the research literature ([#68](https://github.com/jakeryderv/sourcesift/issues/68))

### Features

* find the research behind a report with ranking and decisions ([#70](https://github.com/jakeryderv/sourcesift/issues/70)) ([76001f8](https://github.com/jakeryderv/sourcesift/commit/76001f89db6ab53483852a7599c6833e357fed23))
* keep news reports locally with manual refresh and bulk text fetch ([#73](https://github.com/jakeryderv/sourcesift/issues/73)) ([5bbf421](https://github.com/jakeryderv/sourcesift/commit/5bbf42130fb56cecd691b3b2a3c3ae53b24e02e3))
* preview a cited source beside its citation number ([#72](https://github.com/jakeryderv/sourcesift/issues/72)) ([cc24fa9](https://github.com/jakeryderv/sourcesift/commit/cc24fa9918ce140995a900db5d0998111d2d60da))


### Refactoring

* make the web app the only interface ([#71](https://github.com/jakeryderv/sourcesift/issues/71)) ([78ca371](https://github.com/jakeryderv/sourcesift/commit/78ca371bfefa0e9c2cb5f6ea1cf4841485480e13))
* trim to science news and the research literature ([#68](https://github.com/jakeryderv/sourcesift/issues/68)) ([68acff0](https://github.com/jakeryderv/sourcesift/commit/68acff0d3bf9fe4947278da1512012621caedf03))

## [0.9.0](https://github.com/jakeryderv/sourcesift/compare/v0.8.0...v0.9.0) (2026-11-29)


### ⚠ BREAKING CHANGES

* narrow the catalog to science, health, and technology news ([#66](https://github.com/jakeryderv/sourcesift/issues/66))

### Features

* group science news into stories across outlets ([#61](https://github.com/jakeryderv/sourcesift/issues/61)) ([5375b65](https://github.com/jakeryderv/sourcesift/commit/5375b655bf80d0fb1884d168a9bceb6dafb15dc4))
* let the model scan the grouped science news ([#64](https://github.com/jakeryderv/sourcesift/issues/64)) ([450adcc](https://github.com/jakeryderv/sourcesift/commit/450adcca332b4c565007ef7f21c0054d71339364))
* narrow the catalog to science, health, and technology news ([#66](https://github.com/jakeryderv/sourcesift/issues/66)) ([15edbf7](https://github.com/jakeryderv/sourcesift/commit/15edbf72c448ea52cfb0dd3519efa0c0d2f57199))
* open a new chat on science news and compare a story with research ([#63](https://github.com/jakeryderv/sourcesift/issues/63)) ([aea4661](https://github.com/jakeryderv/sourcesift/commit/aea4661f940f18dd8b4a86a8676e19e6092fccc7))
* search research papers so news can be compared with research ([#58](https://github.com/jakeryderv/sourcesift/issues/58)) ([c84ee31](https://github.com/jakeryderv/sourcesift/commit/c84ee3136b68b507a53b3a326c2b65326b431ad0))


### Bug Fixes

* make paper searches recover from empty and failed requests ([#62](https://github.com/jakeryderv/sourcesift/issues/62)) ([7c8a261](https://github.com/jakeryderv/sourcesift/commit/7c8a261a70beb79abc729ac9ef2c85a1b91f386f))
* read articles on pages where strict extraction finds nothing ([#60](https://github.com/jakeryderv/sourcesift/issues/60)) ([2b8328b](https://github.com/jakeryderv/sourcesift/commit/2b8328b5e52a505f909f71f9fadc53249d84bc55))
* report outlets the news scan listed as sources used ([#65](https://github.com/jakeryderv/sourcesift/issues/65)) ([ffa44dd](https://github.com/jakeryderv/sourcesift/commit/ffa44dd0bc7e59260ade2ca98e566477d1ca1d08))

## [0.8.0](https://github.com/jakeryderv/sourcesift/compare/v0.7.0...v0.8.0) (2026-11-25)


### Features

* add US labor and price statistics from the Bureau of Labor Statistics ([#54](https://github.com/jakeryderv/sourcesift/issues/54)) ([d1e8273](https://github.com/jakeryderv/sourcesift/commit/d1e8273227c05823ba2d2b5ae881b8a0d1c167b9))
* keep and show earlier versions of a revised artifact ([#57](https://github.com/jakeryderv/sourcesift/issues/57)) ([aaf2543](https://github.com/jakeryderv/sourcesift/commit/aaf2543aa6cafef594880ce0c6b8943c309e9e41))
* number citations in exported artifacts ([#56](https://github.com/jakeryderv/sourcesift/issues/56)) ([67a23fb](https://github.com/jakeryderv/sourcesift/commit/67a23fba3bd20d330fe6cf92012cf6cf5b1fa603))
* read sites that refuse robots.txt, and take more items per feed ([#55](https://github.com/jakeryderv/sourcesift/issues/55)) ([1fbeb1b](https://github.com/jakeryderv/sourcesift/commit/1fbeb1b4794eab8becaccab06859b420d21828e9))
* summarize table rows for charts and let the model read them ([#53](https://github.com/jakeryderv/sourcesift/issues/53)) ([d69197b](https://github.com/jakeryderv/sourcesift/commit/d69197b99ed3e5636b979ad223943c8d3cf12cbd))


### Bug Fixes

* correct problems found while testing the web app ([#50](https://github.com/jakeryderv/sourcesift/issues/50)) ([3ce55b6](https://github.com/jakeryderv/sourcesift/commit/3ce55b6a576785c877b2b4dbec1b87d81b70e8dd))


### Performance

* send the model less repeated text in each request ([#52](https://github.com/jakeryderv/sourcesift/issues/52)) ([41a8663](https://github.com/jakeryderv/sourcesift/commit/41a866328004054c74afa105421bb144f1a4972f))

## [0.7.0](https://github.com/jakeryderv/sourcesift/compare/v0.6.0...v0.7.0) (2026-11-25)


### ⚠ BREAKING CHANGES

* lay the web app out as chats, chat, and an artifact pane with export ([#48](https://github.com/jakeryderv/sourcesift/issues/48))
* save each conversation in its own folder, with a list to reopen from ([#47](https://github.com/jakeryderv/sourcesift/issues/47))
* replace widgets and reports with figures and artifacts ([#46](https://github.com/jakeryderv/sourcesift/issues/46))
* remove the terminal chat and make the web app the interactive interface ([#45](https://github.com/jakeryderv/sourcesift/issues/45))
* draw visuals with Plotly from tables and drop automatic refresh ([#43](https://github.com/jakeryderv/sourcesift/issues/43))
* add typed data sources, widgets, and visuals in results ([#39](https://github.com/jakeryderv/sourcesift/issues/39))

### Features

* add a weather source and a map widget with live radar ([#41](https://github.com/jakeryderv/sourcesift/issues/41)) ([19d5e01](https://github.com/jakeryderv/sourcesift/commit/19d5e018e29f09b4046557e07f4d90f7acfd0889))
* add typed data sources, widgets, and visuals in results ([#39](https://github.com/jakeryderv/sourcesift/issues/39)) ([d260aa1](https://github.com/jakeryderv/sourcesift/commit/d260aa18b43ba04db3d0f11cda2ba61debf4c34e))
* **chat:** add /sources to browse the catalog and limit a conversation's sources ([#36](https://github.com/jakeryderv/sourcesift/issues/36)) ([de38fb8](https://github.com/jakeryderv/sourcesift/commit/de38fb8986fe04ad971c65cf3d546081b8efe05e))
* draw visuals with Plotly from tables and drop automatic refresh ([#43](https://github.com/jakeryderv/sourcesift/issues/43)) ([b416cdb](https://github.com/jakeryderv/sourcesift/commit/b416cdbc621939581c20f564ea8fb09eee3baf32))
* include visuals in reports, with chart images from the web app ([#44](https://github.com/jakeryderv/sourcesift/issues/44)) ([a030878](https://github.com/jakeryderv/sourcesift/commit/a030878a7fb9a5ae0ab50786bcf1b8845bb5e387))
* lay the web app out as chats, chat, and an artifact pane with export ([#48](https://github.com/jakeryderv/sourcesift/issues/48)) ([f47e574](https://github.com/jakeryderv/sourcesift/commit/f47e574f5ca628928aebd0022e0670ddbb1f33b4))
* remove the terminal chat and make the web app the interactive interface ([#45](https://github.com/jakeryderv/sourcesift/issues/45)) ([804ac1e](https://github.com/jakeryderv/sourcesift/commit/804ac1e62f33d75d602563626fcac343f705a2f5))
* replace widgets and reports with figures and artifacts ([#46](https://github.com/jakeryderv/sourcesift/issues/46)) ([88a355d](https://github.com/jakeryderv/sourcesift/commit/88a355dbd0b72fdfdba78115922c60f8a9af5c37))
* save each conversation in its own folder, with a list to reopen from ([#47](https://github.com/jakeryderv/sourcesift/issues/47)) ([b2bdfda](https://github.com/jakeryderv/sourcesift/commit/b2bdfda3e97a3177ee5379397ec942b0e4c8d9bd))
* **web:** add ssift web, a local page that draws charts, tables, and figures ([#40](https://github.com/jakeryderv/sourcesift/issues/40)) ([39a3c8e](https://github.com/jakeryderv/sourcesift/commit/39a3c8e0108cfcb90e6faa702e85c26cce985f4b))
* **web:** show agent activity, group visuals in one card, and restyle the chat ([#42](https://github.com/jakeryderv/sourcesift/issues/42)) ([45b3bfc](https://github.com/jakeryderv/sourcesift/commit/45b3bfc756a19809eca736eb5e21c1ee9376d60c))


### Documentation

* describe artifacts, figures, saved conversations, and the web layout ([#49](https://github.com/jakeryderv/sourcesift/issues/49)) ([3ae95ee](https://github.com/jakeryderv/sourcesift/commit/3ae95ee148d70018758a48c648a6d9fac6adbd9c))
* propose a local web app with typed data sources and display blocks ([#38](https://github.com/jakeryderv/sourcesift/issues/38)) ([e6438c5](https://github.com/jakeryderv/sourcesift/commit/e6438c5b019e74110eabf726af6ad0aa2dc46cb6))

## [0.6.0](https://github.com/jakeryderv/sourcesift/compare/v0.5.0...v0.6.0) (2026-11-21)


### Features

* **chat:** add /read and /evidence and reuse feeds within a conversation ([#30](https://github.com/jakeryderv/sourcesift/issues/30)) ([ca438fd](https://github.com/jakeryderv/sourcesift/commit/ca438fdacc52827ac139fb3d08c41ae9116d538b))
* **chat:** add opt-in saved conversations with --save and --continue ([#33](https://github.com/jakeryderv/sourcesift/issues/33)) ([5fd8f54](https://github.com/jakeryderv/sourcesift/commit/5fd8f547e84f95e5ff9ac6bc98c52dd29f712818))
* **cli:** add --json output for ask ([#28](https://github.com/jakeryderv/sourcesift/issues/28)) ([2899169](https://github.com/jakeryderv/sourcesift/commit/2899169f184d2ab471c1613e15f29fa41cfdccc3))
* save answers as Markdown reports ([#29](https://github.com/jakeryderv/sourcesift/issues/29)) ([2b5f06b](https://github.com/jakeryderv/sourcesift/commit/2b5f06b2ffc9b73b495f50e4268bdc81855ac3a3))
* **sources:** add 20 feeds for world news, science, health, tech, and policy ([#31](https://github.com/jakeryderv/sourcesift/issues/31)) ([9f27444](https://github.com/jakeryderv/sourcesift/commit/9f27444ed4142335328585e1318be4774f92acfb))
* **sources:** add live data sources for Hacker News and US Treasury ([#32](https://github.com/jakeryderv/sourcesift/issues/32)) ([6885970](https://github.com/jakeryderv/sourcesift/commit/6885970852acf08d341f9839ea7acba308b573e1))


### Bug Fixes

* silence the urllib3 SOCKS warning printed on every command ([#35](https://github.com/jakeryderv/sourcesift/issues/35)) ([1133ecb](https://github.com/jakeryderv/sourcesift/commit/1133ecb3f9d12b34125b0c8dc4b18efae28a99fa))
* surface provider error reasons and use a bare User-Agent ([#27](https://github.com/jakeryderv/sourcesift/issues/27)) ([e7ab60c](https://github.com/jakeryderv/sourcesift/commit/e7ab60cdf60c41b802edcfb60df377a3e145f639))


### Documentation

* add Quarto architecture overview ([#25](https://github.com/jakeryderv/sourcesift/issues/25)) ([49a8d9d](https://github.com/jakeryderv/sourcesift/commit/49a8d9dee74887a171c192f6a1c192743f0d690e))
* record the follow-up round in the roadmap and README ([#34](https://github.com/jakeryderv/sourcesift/issues/34)) ([fe05b52](https://github.com/jakeryderv/sourcesift/commit/fe05b52788208dc051c8ca6ce9735f8df12989f9))

## [0.5.0](https://github.com/jakeryderv/sourcesift/compare/v0.4.0...v0.5.0) (2026-10-15)


### Features

* **chat:** complete model IDs from the OpenRouter catalog ([#23](https://github.com/jakeryderv/sourcesift/issues/23)) ([2d269fe](https://github.com/jakeryderv/sourcesift/commit/2d269fe49d093f168325bc54c5cba219d38632bc))

## [0.4.0](https://github.com/jakeryderv/sourcesift/compare/v0.3.2...v0.4.0) (2026-10-15)


### Features

* **chat:** add fuzzy command and file pickers with interactive setup ([#21](https://github.com/jakeryderv/sourcesift/issues/21)) ([f73edc2](https://github.com/jakeryderv/sourcesift/commit/f73edc2e163470d690ac886bcdc88263fd02a78b))

## [0.3.2](https://github.com/jakeryderv/sourcesift/compare/v0.3.1...v0.3.2) (2026-10-15)


### Bug Fixes

* **chat:** use conventional prompt and slash command controls ([#19](https://github.com/jakeryderv/sourcesift/issues/19)) ([e9344f9](https://github.com/jakeryderv/sourcesift/commit/e9344f98d300c1d15b59e74d6f06404362709664))

## [0.3.1](https://github.com/jakeryderv/sourcesift/compare/v0.3.0...v0.3.1) (2026-10-15)


### Bug Fixes

* **chat:** harden cancellation and session checks ([#17](https://github.com/jakeryderv/sourcesift/issues/17)) ([b6ffa23](https://github.com/jakeryderv/sourcesift/commit/b6ffa23b04cf77fe379466cc224c2c142d359fb0))

## [0.3.0](https://github.com/jakeryderv/sourcesift/compare/v0.2.0...v0.3.0) (2026-10-15)


### Features

* **chat:** add interactive research sessions and terminal UI ([#15](https://github.com/jakeryderv/sourcesift/issues/15)) ([84a764f](https://github.com/jakeryderv/sourcesift/commit/84a764fa978981702528bcd4ff6f7bca85e8125a))

## [0.2.0](https://github.com/jakeryderv/sourcesift/compare/v0.1.0...v0.2.0) (2026-10-15)


### Features

* **research:** add registered sources and grounded research ([#13](https://github.com/jakeryderv/sourcesift/issues/13)) ([d4b33d4](https://github.com/jakeryderv/sourcesift/commit/d4b33d4bcba6515b760964e7bc6b24dc210a9ecc))

## [0.1.0](https://github.com/jakeryderv/sourcesift/compare/v0.0.2...v0.1.0) (2026-10-14)


### Features

* add composable ssift command line interface ([#11](https://github.com/jakeryderv/sourcesift/issues/11)) ([8c8cf13](https://github.com/jakeryderv/sourcesift/commit/8c8cf13c187e102552a47dcbbfc54de29d8b04f7))
* add configuration and bounded request context ([#8](https://github.com/jakeryderv/sourcesift/issues/8)) ([89bb489](https://github.com/jakeryderv/sourcesift/commit/89bb48902aa24a3e1013a721861227ea38680571))
* implement bounded OpenRouter agent SDK ([#10](https://github.com/jakeryderv/sourcesift/issues/10)) ([ebe44c5](https://github.com/jakeryderv/sourcesift/commit/ebe44c5fdf89a9007f010dc727fddf9b28168d88))

## [0.0.2](https://github.com/jakeryderv/sourcesift/compare/v0.0.1...v0.0.2) (2026-10-14)


### Documentation

* Document the proposed SourceSift architecture and interfaces ([af28858](https://github.com/jakeryderv/sourcesift/commit/af288586b4f5d0639422664571ea392f3e271cb7))
* Add the roadmap and use cases, and separate archived course documents ([43171fc](https://github.com/jakeryderv/sourcesift/commit/43171fc8057b7490f4a55583d0f0654df7d826ba))

### Maintenance

* Add automated release PRs, version and lockfile consistency checks, and package validation across Python 3.11–3.14.

## 0.0.1 (2026-10-14)

### Initial scaffold

- Publish the initial Python package with Apache 2.0 licensing.
- Add uv development checks, Python 3.11–3.14 CI, distribution validation, and PyPI Trusted Publishing.
- Expose the scaffold `hello()` function; research and CLI functionality remain planned.
