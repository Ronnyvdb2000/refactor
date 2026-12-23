# BeursSignalen: hervatten na providerlimiet

Run 51252867163 stopte op 23 december 2026 om 05:15 UTC bij MAT na een Yahoo-limiet en één herpoging. De voorbereiding mislukte; publicatie en rapportage zijn overgeslagen. Deze oude run heeft geen checkpoint en kan niet achteraf worden hervat.

Nieuwe voorbereidingen bewaren bij een providerpauze de voltooide analyses (inclusief vastgestelde ontbrekende brondata) per ticker en VS-markttype. Een checkpoint is geen publiceerbare selectie. Alle beursrangschikkingen worden bij hervatting opnieuw berekend met de bewaarde analyses en de nog ontbrekende analyses.

De centrale planner kan zowel een centraal gemarkeerde cyclus als een handmatig gestarte dagelijkse BeursSignalen-run hervatten. Hij wacht minimaal een uur na voltooiing, controleert dezelfde UTC-dag, code en repository, uitgesloten publicatie/rapportage en een niet-verlopen exact checkpointartifact. Maximaal drie pogingen, inclusief oorspronkelijke runs en eventuele jobherpogingen. Een nieuwe dispatch gebruikt resume_run_id; geen failed-jobs rerun. De worker controleert daarnaast gewijzigde inputs, oorspronkelijke waarnemingstijden, digest en de checkpointpauze.

Handmatig kan run_01beurssign.yml op main met resume_run_id worden gestart. Laat pipeline_slot leeg voor een oorspronkelijke handmatige scan; gebruik bij een centrale cyclus het oorspronkelijke tijdslot. Oude UTC-dagen, gewijzigde code of inputs en reeds gepubliceerde runs worden geweigerd.

De beslisdatum blijft de echte beschikbaarheidsdag. Het oorspronkelijke run-ID en de oorspronkelijke waarnemingstijden blijven bewaard. Ontbrekende brondata blijven als beperking zichtbaar. Dit herstelt geen ontbrekende historische bronmomenten en garandeert geen beschikbaarheid van Yahoo.
