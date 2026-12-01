# Echte paper-opslag en PostgreSQL-herstel — 1 december 2026

De operationele paper-berekening en het herstel van de vastgelegde wijzigingen
zijn bewezen op een geïsoleerde R2-kopie. De volledige dagelijkse productieketen
is **niet** bewezen; productie blijft Supabase.

## Bewijs

| Controle | Resultaat | GitHub-run |
|---|---|---|
| Verse alleen-lezen bronkopie, 36 tabellen / 363.839 rijen | Herstel en inhoud gecontroleerd; v1-protocolverschil gevonden | [46582528145](https://github.com/Ronnyvdb2000/refactor/actions/runs/46582528145) |
| Bevroren v1-opvolging, v2-berekening en meldingscontrole | 236 bevestigde transacties; daarna herstelgeheugenfout | [46583791929](https://github.com/Ronnyvdb2000/refactor/actions/runs/46583791929) |
| Gerichte herstelherhaling | Fout bij transactie 151: PostgreSQL 53200 / OutOfMemory | [46587220847](https://github.com/Ronnyvdb2000/refactor/actions/runs/46587220847) |
| Herstel na correctie, exact dezelfde opgeslagen wijzigingen | Geslaagd, inclusief tabelvingerafdrukken en meldings-idempotentie | [46588459364](https://github.com/Ronnyvdb2000/refactor/actions/runs/46588459364) |
| PostgreSQL 17-opslagtests | 150 geslaagd | [46588465062](https://github.com/Ronnyvdb2000/refactor/actions/runs/46588465062) |
| Volledige offline suite | 1.560 geslaagd, 67 overgeslagen, 19 subtests geslaagd | [46588465027](https://github.com/Ronnyvdb2000/refactor/actions/runs/46588465027) |

De geteste correctie staat in `4cf2f360642be52cc25f978e185fba8ee340e468`.
Het eindartefact is `project-r2-paper-probe-46588459364`, ID `15458601271`.
De gebruikte checkpoint is
`98bb16177c65c3eddbaa03d838fde0e556f0d3d042268fc2513aa7d85c0b8a94`;
de geïsoleerde namespace is `project/v1/probes/46583791929`.
De laatste herstelrun is omstreeks 07:14 Belgische tijd geslaagd.

## Uitgevoerde correcties

De model-launchers hielden de voorbereide R2-context niet vast wanneer zij een
apart Python-proces startten. Op R2 draaien modelmodules nu binnen dezelfde
voorbereide context; op Supabase blijft het bestaande subprocessgedrag behouden.
Een native test bevestigt dat een geneste modelwijziging een herstart overleeft.

De v1-paperopvolging stopte op een gewijzigde trainingshash. Zij gebruikt nu
dezelfde bestaande strikte controle als de v2-dispatcher: alleen een andere
trainingshash mag worden gevolgd, zonder nieuwe beslissingen onder dat oude
protocol. Wijzigingen in uitvoering of economische aannames blijven blokkerend.
In de echte kopie verschilde voor zowel v1 als v2 uitsluitend
`implementation_hash`. Beide bevroren uitvoeringsbestanden zijn ongewijzigd.

Herstel hield eerder de volledige transactiereeks open in één lokale
PostgreSQL-transactie. Tijdelijke foreign-key-validatieobjecten hielden daardoor
vergrendelingen vast totdat het gedeelde lockgeheugen uitgeput raakte.
Dit is lokaal met de oude code gereproduceerd: een reeks van 180 transacties
met 32 foreign keys faalde bij transactie 78 met dezelfde foutcode 53200 en
`out of shared memory`; PostgreSQL noemde `max_locks_per_transaction` als hint.

Herstel valideert en commit nu iedere oorspronkelijke transactie samen met
haar herstelgrens en gecontroleerde sequentiestanden. De controles blijven
intact en de vergrendelingen komen tussentijds vrij. De applicatie wordt pas
gebonden nadat de volledige reeks geslaagd is. PostgreSQL-sequentieaanpassingen
zijn niet terugdraaibaar; bij een fout of onderbroken herstel moet altijd opnieuw
van de checkpoint worden gestart. Iedere fout vereist nog steeds
het weggooien van de lokale database. De lange regressietest slaagt nu; een
extra test bevestigt dat een latere fout geen gedeeltelijke database blootstelt.

## Opgeslagen en herstelde toestand

| Tabel | Rijen na herstel |
|---|---:|
| paper_trials | 2 |
| paper_batches | 1 |
| paper_prices | 233 |
| paper_nav | 0 |
| paper_reports | 8 |
| paper_notices | 1 |

Alle zes tabelvingerafdrukken kwamen exact overeen met de toestand vóór het
wissen van de lokale database. De bron bevatte zes rapporten; de paper-fase
voegde er twee toe. De broncontrole telde 235 koerstickers voor het bestaande
mandje. De echte schrijffase duurde ongeveer 19 minuten exclusief herstel
(20m25s voor de volledige workflowstap); de succesvolle hersteljob duurde 3m55s.
Die tijden gelden voor deze specifieke kopie en zijn geen volledige-dagbenchmark.

## Grenzen en open werk

- Er is geen productie-head gewijzigd en er zijn geen Supabase-rijen gewijzigd.
- Er zijn geen externe berichten verstuurd. De notificatiefase had nul nieuwe
  meldingen; dit is geen bewijs van echte Telegram-bezorging.
- V1 rapporteerde `missing_prices` en `insufficient_history`; v2 had geen nieuw
  mandje en eveneens onvoldoende meetgeschiedenis. Er waren nul afgesloten
  mandjes en nul NAV-rijen. Dit bewijst geen rendement of complete meetperiode.
- De herstelherhaling gebruikte dezelfde geverifieerde checkpoint en bestaande
  transactielog; de koersen zijn niet opnieuw opgehaald.
- Bronbots, sel_par-verversing, modelproductie en andere relevante workflowgroepen
  moeten nog op voorbereide R2-routes worden uitgevoerd. De statische inventaris
  toont nog 84 Supabase-/onvoorbereide jobs, inclusief onderzoek en onderhoud.
- De volledige dagelijkse keten, echte bezorging, invoercontinuïteit en de
  productie-omschakeling blijven open. Productie-opruiming blijft geblokkeerd.

Het proefverzoek is opnieuw gepauzeerd. Zie ook
[het PostgreSQL-runnerontwerp](project_postgres_runner.md) en
[de workflowinventaris](project_r2_workflow_inventory.md).
