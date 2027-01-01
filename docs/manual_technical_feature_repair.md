# Expliciet technisch featureherstel

Normale featurebouw houdt de minimumdekking van 80%. Ook handmatig bronherstel alleen verandert die grens niet.

Alleen een handmatige main-run met zowel `allow_partial_sources` als `allow_partial_technicals` kan complete snapshots van de exacte laatste selectiedag vrijgeven met minimaal 50% dekking en minimaal 500 geldige tickers. Alle overige rijen blijven uitgesloten; openstaande verwerking, ongeldige prijzen/datums/features, ontbrekende onderdelen en onjuiste duurzame herkomst blijven blokkeren.

Het manifest legt de aantallen, uitzonderingspolicy en handmatige oorsprong vast. Producent en consumenten controleren dezelfde policy. Berichten over de featurebron vermelden de beperkte dekking; de selecties vertegenwoordigen alleen het beschikbare deel, dat bijvoorbeeld geografisch vertekend kan zijn. Modellen behouden hun eigen minimale rijenaantallen en kenmerkcontroles.

De aanleiding is herstelrun 53103219747: op 31 december waren 794 van 1512 snapshots volledig. Bij veel Europese symbolen ontbrak die handelsdag of de slotkoers. Die ontbrekende gegevens worden niet ingevuld of als actuele gegevens gepresenteerd. Voorbereiding kan binnen de bestaande 24-uursgrens via `prepared_run_id` worden hergebruikt, met alle bestaande controles op herkomst en payload.
