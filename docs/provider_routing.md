# Gratis bronvolgorde: eerste bron → Yahoo → derde bron

De routerkern verwerkt per bron alleen de nog ontbrekende tickers. Een
geaccepteerd pakket wordt niet vervangen of aangevuld door een volgende bron.
Een quota- of toegangsfout stopt die bron voor de hele batch; eerdere goede
pakketten blijven beschikbaar. Programmeerfouten worden niet verborgen.

Voor Hoogland geldt een afzonderlijke complete-pakketcontrole, inclusief
identiteit, ophaaltijd, numerieke velden, valuta en expliciet gecontroleerde
velddefinities. Het samenvoegen van losse financiële velden is niet toegestaan.
De bestaande Hoogland-berekening kan nog steeds onvolledige Yahoo-gegevens
als onbekend behandelen; deze nieuwe, strengere router is nog niet aangesloten.

Status: geteste routerkern, geen actieve productie-uitwijk. De gratis
Finnhub-sleutel ontbreekt volgens proef 51580266212. De gratis Twelve Data-
toegang is evenmin ingericht. Een provider wordt pas aangesloten nadat zijn
symbolen, toegang en velddefinities echt gecontroleerd zijn. Finnhub levert
niet automatisch alle Hoogland-velden en is geen Europese vervanger.
Koersen krijgen een eigen pakketcontrole; financiële gegevens worden niet
als koershistorie gebruikt. Geen betaalde of demonstratiebron als vervanging.
