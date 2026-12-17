# Besluit: huidige rendementsanalyse behouden

Besluitdatum: 17 december 2026. Status: vervanging gepauzeerd; huidige productieanalyse behouden.

## Keuze en afbakening

De bestaande forward-returnanalyse en parameteranalyse blijven de productieroute. De onderzochte datumcohort-HAC- en vaste-kalenderblokkenkandidaten worden niet ingevoerd. Deze wijziging bevat uitsluitend documentatie; scripts, workflows, scoring, modelpublicatie en Telegramgedrag veranderen niet.

De expliciete foutstatus bij ontbrekende of ongeldige HAC-inferentie blijft behouden. Er komt geen stille terugval op gewone standaardfouten. Ontbrekende rendementen blijven onbekend en worden niet als nul of als volledig verlies ingevuld.

Verdere ontwikkeling van vervangende toetsen wordt gepauzeerd. Een eventueel vervolg vereist een nieuwe concrete aanleiding en een afzonderlijk voorstel.

## Reden

De huidige keten vervangen voegt complexiteit en veranderingsrisico toe. De onderzochte alternatieven verbeteren sommige synthetische situaties, maar halen geen voldoende betrouwbaar foutniveau over de onderzochte afhankelijkheidsstructuren. Hun invoering is daarmee niet gerechtvaardigd.

Dit besluit betekent niet dat de gewone t-toets statistisch is gevalideerd of dat de alternatieven overal slechter zijn. Technisch geslaagde workflows en bruikbare beschrijvende rapporten bewijzen geen correcte p-waarden. Overlappende rendementen en gelijktijdige aandelen kunnen de onzekerheid onderschatten; FDR per horizon beheerst niet automatisch alle onderzochte horizons en analyses gezamenlijk.

## Onderzoeksbasis

De simulaties gebruikten twee strategieën met elk tien aandelen, horizons 5/10/20 dagen en 500 herhalingen per scenario. Het bedoelde ongecorrigeerde foutniveau was 5%. Voorbeelden hieronder gelden voor strategie 0 / 20 dagen, tenzij anders vermeld.

| Kandidaat en scenario | Waargenomen valse meldingen |
| --- | ---: |
| Gewone rij-t-toets, overlap en gedeelde marktschokken, seed 1729 | 87,4% |
| Datumcohort-HAC, hetzelfde scenario en dezelfde seed | 13,2% |
| Vaste blokken, overlap en gedeelde marktschokken, seed 982451653 | 4,2% |
| Vaste blokken, langdurige AR(1)-afhankelijkheid met φ=0,98, seed 32452843 | 15,0% |
| Vaste blokken, dezelfde afhankelijkheid en 1.260 selectiedagen | 18,4% |

De blokkenmethode bereikte bij langdurige afhankelijkheid maximaal 41,2% valse meldingen over de zes afzonderlijke toetsen. Gezamenlijke BY gaf in dat scenario in 20,8% van de herhalingen minstens één valse melding. Meer historie alleen repareerde de aanname over afhankelijkheid dus niet.

De verschillende seeds maken de drie kandidaten geen volledig gepaarde vergelijking. De resultaten zijn synthetisch en bewijzen geen werkelijk strategierendement. Willekeurige driftregimes hebben nul ensemblegemiddelde maar kunnen lang lokale drift houden. Een kandidaat die te weinig geschikte datums of blokken heeft, levert een onbeschikbare toets op; dat telt niet als geslaagde foutcontrole.

Het onderzoeksbewijs en de reproduceerbare scripts blijven bewaard in [onderzoekscommit 4ea0b62](https://github.com/Ronnyvdb2000/refactor/tree/4ea0b62a346aac1afd67e567569967843a19f1f0), voorafgaand aan de documentatiekeuze in [PR #128](https://github.com/Ronnyvdb2000/refactor/pull/128). De experimentele modules uit die commit worden met dit besluit niet aan de productiebranch toegevoegd. De 58 gerichte tests uit het onderzoek controleerden de implementatie; zij maakten de statistische methode niet geldig.

## Interpretatie van de huidige rapporten

Gemiddelden, aantallen, spreiding en datadekking blijven bruikbaar als beschrijvende of verkennende informatie. P-waarden en significantiemarkeringen gelden als verkennende aanwijzingen, niet als zelfstandig bewijs van voorspelkracht of meerwaarde tegenover een benchmark. Een onbeschikbare HAC-toets blijft zichtbaar onbeschikbaar.

De bestaande modelkwaliteitscontroles en blokkades blijven leidend. Dit document wijzigt geen toelatingsregels en geeft geen vrijstelling van die controles.

## Voorwaarden voor heroverweging

Een nieuwe methode komt pas in aanmerking na een concrete behoefte, expliciete aannames over afhankelijkheid en stationariteit, vooraf vastgelegde kalibratie met onafhankelijke simulaties en vergelijking op echte gegevens. Ook beschikbaarheid, verlies van gegevens en detectiekracht moeten worden beoordeeld. Blokbreedtes of andere instellingen bijstellen op reeds bekeken uitkomsten geldt niet als onafhankelijke validatie.
