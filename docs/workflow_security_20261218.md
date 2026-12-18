# Workflowrechten, Action-pins en foutzichtbaarheid — 18 december 2026

Deze wijziging adresseert de vier concrete auditpunten op main `8c22ee0`:
workflowrechten, veranderlijke Action-tags, brede stille exceptionhandlers en
ontbrekende gerichte Graham-tests. Dit is een code-/configuratiecorrectie;
productie-uitvoering en volledige dagelijkse ketenacceptatie blijven aparte
bewijsvragen. Er zijn geen productie-workflows of Telegramberichten gestart.

## Rechten: expliciet en beperkt tot de betreffende job

| Controle | Voor deze wijziging | Met deze wijziging |
|---|---:|---:|
| Workflows zonder bovenliggend permissions-blok | 32 | 0 |
| Uitvoerbare jobs zonder permissions op workflow- of jobniveau | 9 in 6 workflows | 0 |
| Workflows die contents: write toestaan | 8 | 6 |
| Jobs met contents: write | 13 effectieve jobs | 10 expliciet begrensde publicatiejobs |

Alle 112 workflows hebben nu standaard `contents: read`. Bestaande expliciete
jobrechten blijven leidend. De Darvas- en UltimateMail-jobs publiceren geen
Git-bestanden en verliezen hun onnodige schrijfrechten. De activatie- en
CSV-opruimworkflow hebben hun schrijfrechten uitsluitend op de publicatiejob.

De tien behouden publicatiejobs staan met reden in
[workflow-security-policy.json](../.github/workflow-security-policy.json):
R2-activering, XGBoost V3-modelpublicatie, tickerlijstpublicatie, beide weekly
bestanden en de handmatige CSV-opruiming. De bestaande R2-/Supabase-keuze blijft
de jobselectie bepalen. Rechten zijn dus niet uitsluitend beoordeeld aan de hand
van het ontbreken van een bovenliggend blok.

## Alle externe Action-verwijzingen zijn vastgezet

De tien gebruikte Action-referenties zijn rechtstreeks via de Git-referenties
van hun oorspronkelijke `actions/*`-repositories gecontroleerd. De huidige tags
wezen allemaal naar commitobjecten. Hun 40-tekens-SHA's, voormalige tags,
repository en bron-URL staan in [action-pins.json](../.github/action-pins.json).

Er zijn **633 externe Action-verwijzingen** vastgezet, inclusief de lokale
composite action die zelf een externe upload-action gebruikt. De korte
versiecommentaren (`# v4`, enzovoort) blijven leesbaar; de uitgevoerde revisie
komt uitsluitend van de commit-SHA. Er is geen overstap naar een andere
Action-majorversie uitgevoerd.

Updates vereisen een nieuwe controle bij de oorspronkelijke repository,
bijwerken van de goedgekeurde pinregistratie en de bijbehorende `uses`-regels,
en een normale PR met CI. Een pin garandeert een vaste revisie, geen foutloze of
veilig bevonden Action-inhoud. De herkomstcontrole en beperking van tokenrechten
blijven nodig.

GitHub beschrijft [job-/workflowrechten](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax#permissions)
en adviseert [Action-pins op volledige commit-SHA's](https://docs.github.com/en/actions/reference/security/secure-use#using-third-party-actions).

## Van 33 brede stille pass-handlers naar 9 beoordeelde uitzonderingen

De AST-inventaris telde 33 `except Exception: pass`-handlers, inclusief de
eenregelige varianten. Die zijn op gedrag beoordeeld:

| Groep | Aantal | Afhandeling |
|---|---:|---|
| Tijdelijke modelbestanden opruimen | 15 | Vangen alleen nog OSError. Een programmeerfout wordt niet meer door deze cleanup genegeerd. |
| Datumconversie | 1 | Alleen TypeError/ValueError; onverwachte fouten worden doorgegeven. |
| Batchkoersvorm verwerken | 1 | Begrensde invoerfouten worden gelogd vóór tickerfallback; onverwachte programmeerfouten worden doorgegeven. |
| Suffixprobes | 2 | Veilige diagnose per kandidaat. Bestaande fatale throttle-/cachefouten blijven doorgegeven. |
| Omzetgroei Dual Momentum | 1 | Diagnose per ticker; een gedeeltelijk mislukte live-scan meldt ONVOLLEDIG en eindigt met een fout. |
| Wisselkoersen Greenblatt/O'Shaughnessy | 2 | Gegevensweigering vermeldt fouttype; geen stille ontbrekende koers. |
| Optioneel dividend / bedrijfsnaam | 2 | Expliciet onbekend dividend of gemelde terugval naar tickernaam. |
| Oorspronkelijke fout of afleverbewijs beschermen | 9 | Bewust behouden, met individuele reden en regressiebewaking. |

De laatste negen staan met functie en toegestane aantallen in de
securitypolicy. Zij beschermen bijvoorbeeld de oorspronkelijke opslagfout tegen
een tweede rollback-/diagnostiekfout. Een mislukte notificatie blijft in de
betreffende routine onbevestigd, wordt zichtbaar gemeld en levert een fout op.
De runregistratie-handler bewaart de bestaande expliciete waarschuwing na de
rollback; dat is geen garantie dat registratie geslaagd is.

Diagnoses voegen fouttype en tickercontext toe, geen willekeurige
providerexceptiontekst die URL's of credentials kan bevatten. De inventaris
betreft stille `pass`-handlers; andere vormen van foutafhandeling en externe
providerbeschikbaarheid hebben hun eigen validatie nodig.

## Gerichte Graham-tests en gevonden correcties

De nieuwe `tests/test_00graham.py` bevat 22 offlinegevallen. Tegen de oude
Graham-implementatie falen er 11 en slagen er 11. De tests onderbouwen niet alleen
importeerbaarheid, maar ook bekende scorewaarden, grenzen, jaarvolgorde,
ongeldige koersen/waarderingen, ontbrekende statements, providerfouten,
deduplicatie, opslagfouten en rapportage.

De toetsing leidde tot deze gerichte correcties:

- Piotroski vergelijkt de nieuwste financiële kolommen met het voorgaande jaar,
  ongeacht de volgorde waarin de provider ze teruggeeft. Ook cashflow wordt op
  dezelfde richting gesorteerd.
- Niet-eindige koersen worden geweigerd. Niet-eindige waarderingsvelden leveren
  geen scorepunt op.
- Een exception bij ophalen/verwerken wordt geen geldige lege selectie.
  Andere tickers worden waar mogelijk verwerkt, maar de scan blijft onvolledig
  en eindigt met een fout. Een lege tickerlijst is eveneens een fout.
- Het rapport noemt een bronkoers en claimt geen EUR-omrekening zonder die te
  hebben uitgevoerd.

De tests zijn geen bewijs dat alle fundamentele bronwaarden historisch tijdig
bekend waren of dat de strategie voorspellende meerwaarde heeft. Eerdere studies
die afhankelijk zijn van de aangepaste financiële jaarvolgorde moeten onder de
gecorrigeerde definitie opnieuw worden beoordeeld.

## Terugval voorkomen

`tests/test_workflow_security.py` controleert alle echte workflows én composite
actions op goedgekeurde volledige SHA's, expliciete standaardrechten, de
afgebakende schrijfrechten en de lijst van bewust behouden stille handlers.
Bestaande gedragstests zoeken Actions op hun repositorynaam; de afzonderlijke
securitytest bewaakt de precieze toegestane revisies. Daardoor worden
gedragstests niet afhankelijk van een veranderlijke major-tag.

`tests/test_source_error_visibility.py` controleert dat een ontbrekende
omzetbron zichtbaar blijft, andere tickers behouden blijven, de live-scan niet
groen eindigt na een bronexception en een onverwachte batch-programmeerfout niet
stil wordt omgezet in ontbrekende koersdata.

De 112 workflowbestanden hebben veel mechanische wijzigingen door de pinning.
De functionele wijzigingen zijn beperkt tot bovenstaande rechten, foutpaden en
Graham-correcties. Lokale validatie: **2451 geslaagd, 88 overgeslagen** in
75,50 seconden met Python 3.12.16; de 81 gerichte workflow-/integratiecontroles
slagen eveneens. Het numerieke dependencycontract en `git diff --check` slagen;
de workflowaudit meldt geen fouten of waarschuwingen. Deze tests zijn geen
uitvoeringsbewijs voor nieuwe productiescans.
