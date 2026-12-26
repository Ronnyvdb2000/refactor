# Duurzame koershistorie: implementatiestatus

Doel: per ticker/provider eenmaal de langste benodigde historie laden en duurzaam
bewaren. Bots lezen daaruit hun eigen venster; de gratis aanvraaglimiet begrenst
verversing, niet de omvang van het opgeslagen universum.

De eerste, nog niet geactiveerde kern staat in `common/history_refresh.py`.
Een bestaande reeks behoudt oudere rijen. Zonder nieuwe sessie volgt geen
provideraanvraag. Bij een nieuwe sessie worden ontbrekende dagen plus 35
kalenderdagen overlap gevraagd. Gewijzigde overlap veroorzaakt een volledige
heraanvraag vanaf de oudste opgeslagen/vereiste datum. Een providerwissel
vereist een afzonderlijke reeks. De caller moet identiteit, OHLCV en feitelijke
beurssessies valideren voordat iets atomair wordt opgeslagen.

Dit is geen operationele R2-historiedatabase. Opslagtransacties, teruglezen door
alle bots, centrale backfillplanning, opslagbudgetten en gerichte hercontrole van
oude correcties moeten nog worden aangesloten en getest. De bestaande
128-tickerpakketten zijn hiermee nog niet vervangen. Een wijziging buiten de
recente overlap is zonder aanvullende corporate-actioncontrole/periodieke audit
niet detecteerbaar; een onveranderde overlap bewijst geen onveranderde oude reeks.

Stooq is kandidaat voor een eenmalige historische import. Op de officiële
historische download- en voorwaardenpagina leverde webtoegang alleen een
JavaScript-verificatiemelding. De cloudbrowser weigerde vervolgens toegang op
URL-beleid. Er is geen download uitgevoerd en geen beveiliging omzeild.
Stooq is dus niet als werkende automatische bron vrijgegeven. Eerst moeten
geautoriseerde toegang, gebruiksvoorwaarden, tickeridentiteit, dekking en
split-/dividendaanpassingen worden bevestigd. Een gebruiker kan voor de proef
een zelf rechtmatig verkregen CSV/bulkbestand en de toepasselijke voorwaarden
aanleveren. Stooq- en Yahoo-rijen worden niet binnen één reeks samengevoegd.
