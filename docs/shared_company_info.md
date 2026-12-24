# Gedeelde bedrijfsgegevens — eerste gecontroleerde stap

De handmatige workflow `company_info_pilot.yml` haalt vier bedrijfspakketten op
(AAPL, RL, ASML.AS, ABF.L), bewaart ze in dezelfde R2-bucket en leest ze via een
nieuwe client terug zonder tweede Yahoo-ophaling. Er worden geen selecties,
orders of Telegram-/e-mailrapporten gepubliceerd.

De `.info`-respons bevat ook koersen. Daarom geldt voorlopig maximaal één uur
hergebruik voor het volledige pakket; er worden geen willekeurige aanbieders,
valuta of verslagperiodes gemengd. Dit is geen oplossing voor wekelijkse
fundamentalsverversing: daarvoor moeten koersen en financiële cijfers eerst
apart worden genormaliseerd. De oorspronkelijke ophaaltijd blijft bewaard.
Onbekende en lege pakketten, throttlefouten en foutieve responsen worden niet
als geslaagde bedrijfsgegevens gecachet.

Opslag: `market-data/v1/company-info/`, maximaal 2 MiB per bundel en 4096 tickers.
De bestaande 256 MiB budgetledger van de koersproef telt deze bundels mee.
Snapshots zijn immutable, hebben een SHA-256-integriteitscontrole en worden
teruggelezen voordat de pointer met een voorwaardelijke CAS-write verandert.
Geen databasewijzigingen, verhoging van het opslagbudget of automatische wisacties.
Bewaarbudget kan dus vollopen; er is nog geen automatische opruiming.

Hoogland heeft een optionele `SHARED_COMPANY_INFO=1` ingang, standaard uit.
De dagelijkse workflow is nog niet omgeschakeld. Eerst moet de handmatige
R2/Yahoo-proef slagen; de verwachte daadwerkelijke besparing is nog niet gemeten.
De bekende Yahoo-pauze en het bestaande checkpoint blijven intact.

De gratis Finnhub-proef gebruikt alleen `RL` en `AAPL`, maximaal tien expliciet
Amerikaanse symbolen, zonder retries, en stopt bij 401/403/429. Ze schrijft
alleen beschikbaarheid van enkele velden uit; geen sleutel of bronwaarden.
Er is GEEN automatische Hoogland-uitwijk actief: forward EPS, analistendefinities,
valuta, datums en de overige vereiste velden zijn nog niet gelijkgesteld.
Voor een echte proef is een gratis sleutel in GitHub-secret `FINNHUB_API_KEY`
nodig. De workflow meldt ontbrekende toegang expliciet, zonder betaalde of
demonstratiegegevens als vervanging te gebruiken. Twelve Data-toegang is nog
niet ingericht; gratis internationale fundamentals zijn niet aangetoond.
