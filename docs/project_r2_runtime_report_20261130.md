# Project R2: echte commit- en herstelproef, 30 november 2026

De geïsoleerde runtimeproef is geslaagd. Productie gebruikt nog Supabase;
geen bronrijen, bestaande proefprotocollen of productie-head zijn gewijzigd.

## Bewijs

- [Geslaagde echte R2-proef](https://github.com/Ronnyvdb2000/refactor/actions/runs/46360566273),
  job 141654554005, afgerond omstreeks 06:37 Belgische tijd.
- 36 oorspronkelijke projecttabellen, 347.837 rijen; volledige tabelinhoud en
  schema eerder gecontroleerd vanuit dezelfde consistente bronexport.
- Gecomprimeerde dump: 51.107.754 bytes.
- Verified manifest SHA-256:
  `e9ebfbb770e445b569f3355d9bd40eb92bda57d876f11a3c64a9a4bf0989c79e`.
- De proef gebruikte de bestaande onveranderlijke R2-kopie; deze tweede poging
  heeft Supabase niet opnieuw geëxporteerd.
- Eigen R2-head, lease en transacties onder
  `project/v1/probes/46360566273`; de productie-head/lease bleven intact.

Twee transacties met inserts, een triggerneveneffect, foreign keys, een update,
identity- en berekende kolommen zijn via de beperkte applicatierol bevestigd in
werkelijke R2-opslag. Alleen lokale probe-rijen werden vervolgens gereset.
Herstel leverde dezelfde rijen en sequentiestanden op; een tweede herstel paste
geen transacties dubbel toe. Daarna kwamen de inhoudshashes van alle 36
ongewijzigde oorspronkelijke projecttabellen opnieuw overeen.

De eerste echte poging vond een fout bij opeenvolgende verbindingscontexten.
De contextstatus wordt nu expliciet beheerd en heeft een native regressietest.
De fout is niet omzeild door controles of bronbescherming uit te zetten.

## Aanvullende controles

[Opslagtests 46360573509](https://github.com/Ronnyvdb2000/refactor/actions/runs/46360573509):
65 tests geslaagd met echte PostgreSQL 17. Dit omvat ook rollback, numerieke
precisie, samengestelde foreign keys, MATCH FULL, triggervervanging na delete,
sequenties, herstartgrenzen, lease-overname, verloren opslagantwoorden,
meerdere verbindingen, runnerbrede blokkering na opslagfouten en SQL/cursor-guards.
Bron/selectie-, research-, modelarchief- en repositorycontroles zijn eveneens
geslaagd. De bestaande Cloudflare Workers-buildcheck blijft rood; die oorzaak
is niet onderzocht in deze migratiestap.

## Wat dit nog niet bewijst

De proef bevestigt opslag- en herstelmechanismen op een volledige projectkopie,
met synthetische mutaties in afzonderlijke probe-tabellen. Zij is geen dagelijkse
productiecyclus op R2 en geen bewijs van gelijkwaardige modeluitkomsten.

Voor omschakeling ontbreken nog de algemene runner-bootstrap en workflowkoppeling,
een gecontroleerde overgang van bevroren paper-engines, begrensde retentie en
compaction, model-/query-equivalentie inclusief sorteergedrag en een geslaagde
volledige dagelijkse keten. De factory weigert daarom nog `PROJECT_DB_BACKEND=r2`.
Er worden pas verdere Supabase-tabellen verwijderd na aantoonbare volledige
omschakeling en een actueel herstelpunt.
