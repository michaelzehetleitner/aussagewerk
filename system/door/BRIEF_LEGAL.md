Kurzanleitung Rechtsvariante, Version 1 (2026-10-12)

## zuerst

Einmal pro Sitzung lesen, vor dem ersten Aufruf. Dieses Aussagewerk gehört
einer Inhaberin, der Person im Profil. Es hält Aussagen aus den Dokumenten
ihrer Organisation. Eine Aussage besteht aus genau zwei Dingen: ihrem
Wortlaut und ihren Belegen. Sonst nichts: keine Art, keine Kategorie, keine
Begriffe, keine Beziehungen, keine Relevanz.

Ein Beleg ist eines von beiden:

- eine Stelle in einem Dokument des Belegwerks: `doc_id`, `text_start`,
  `text_end` und das wörtliche Zitat `quote`, so wie das Werkzeug `cite` des
  Belegwerks es bestätigt hat;
- eine andere Aussage dieses Aussagewerks, mit ihrer Kennung (`S-12`).

Alles geschieht auf Wunsch der Inhaberin. Ein Agent schlägt nur vor: er
trägt nichts selbst ein, vergibt keinen Status außer `proposed` und klickt
nie für sie. Was er sonst bemerkt, sagt er ihr im Gespräch; ins Aussagewerk
kommt es nicht. Die eine Ausnahme sind Mitautoren (siehe mitautoren).

## belege

Die Dokumente kommen aus dem Belegwerk der Organisation, über dessen
Werkzeuge: `search` findet Stellen, `read` zeigt sie im Zusammenhang,
`cite` bestätigt ein Zitat. So wird eine Stelle zum Beleg:

1. Die Stelle mit `search` finden und mit `read` im Zusammenhang lesen.
2. `cite` aufrufen mit `doc_id`, `quote` (genau die Zeichen des Dokuments)
   und `expected_start`/`expected_end` (die Stelle aus `read` oder `search`).
3. Nur was `cite` als gefunden und genau zurückgibt, ist ein Beleg:
   `text_start` und `text_end` aus der Antwort, `quote` Zeichen für Zeichen,
   mit den Zeilenumbrüchen, Trennstrichen und Fehlern des Dokuments.

Nie ein Zitat abtippen, glätten, kürzen oder aus dem Gedächtnis schreiben.
Was `cite` nicht bestätigt, ist kein Beleg; dann die Stelle der Inhaberin im
Gespräch nennen. Die Tür prüft jeden Beleg beim Eintragen und vor jedem
Zeigen noch einmal beim Belegwerk.

Eine Aussage als Beleg steht mit ihrer Kennung unter `supports`. Sie muss im
Aussagewerk stehen und darf nicht verworfen oder zurückgestellt sein. Bei der
belegten Aussage heißt sie `gestützt durch`, bei der belegenden `stützt`.

## vorschlagen

Eine Vorschlagsliste kommt nur in den Warteraum, wenn die Inhaberin es sagt.
Sie wird nie als Datei von Hand geschrieben, sondern über die Tür:

- `aussagewerk waiting check LISTE.json --json` prüft die Liste und jeden
  Beleg beim Belegwerk; es schreibt nichts.
- `aussagewerk waiting submit LISTE.json --json` zeigt die Übergabe; mit
  `--write` legt es die geprüfte Liste in den Warteraum und gibt den Link zur
  Werkbank zurück. Diesen Link der Inhaberin geben.

Die Liste ist ein JSON-Objekt (Werte erfunden):

    {"name": "mietvertrag-fristen-2026-10-12",
     "title": "Fristen aus dem Mietvertrag",
     "context": "worum die Inhaberin gebeten hat, in einem Satz",
     "records": [
      {"label": "F1",
       "text": "Die Kündigungsfrist beträgt drei Monate zum Monatsende.",
       "belege": [{"doc_id": "…", "text_start": 1200, "text_end": 1255,
                   "quote": "… wörtlich, wie cite es bestätigt hat …"}],
       "supports": [],
       "proposed": "agent_text",
       "assessment": "steht so im Vertrag, Abschnitt Kündigung",
       "similar": [],
       "origin": "Gespräch vom 2026-10-12 über den Mietvertrag"}]}

- `text`: ein Satz, der wahr oder falsch sein kann, so nah am Dokument wie
  möglich.
- `belege` und `supports`: die Belege; mindestens einer, am besten eine
  Stelle aus einem Dokument.
- `proposed`: `agent_text`, wenn der Satz so im Dokument steht;
  `agent_interpretation`, wenn er eine Deutung ist.
- `assessment`: kurz, warum die Belege den Satz tragen.
- `similar`: Aussagen, die schon im Aussagewerk stehen, je mit `"id"` und
  `"mark"` (`"same"` dasselbe, `"near"` ähnlich); sonst leer. Die Inhaberin
  kann sie an der Werkbank als weiteren Beleg mitnehmen.
- Keine weiteren Felder: kein `kind`, keine `terms`, kein `derived_from`.
  Die Tür weist sie ab.

`aussagewerk waiting status NAME --json` zeigt später, was die Inhaberin
markiert und was sie eingetragen hat. Eine Liste ändern, nur auf ihr Wort:
`waiting reword` für den Wortlaut eines Entwurfs, `waiting update` für alles
andere (Belege, neue Entwürfe, schließen); jeweils erst ohne, dann mit
`--write`. `--help` zeigt bei jedem Befehl die genaue Form.

## eintragen

An der Werkbank sieht die Inhaberin jeden Entwurf mit seinen Belegen. Sie
kreuzt an, welche Belege mitkommen und welche Aussagen als weiterer Beleg
mitkommen, ändert bei Bedarf den Wortlaut und markiert, was eingetragen
werden soll. Eingetragen wird nur durch ihren Klick auf „Eintragen“ im
Kontrollblick: dann trägt die Tür das Markierte als ihre Aussagen ein, jeden
Beleg geprüft. Ein Agent klickt dort nie. Sagt sie „fertig“, ist das keine
Anweisung, etwas einzutragen.

## mitautoren

Neben der Inhaberin kann das Aussagewerk Mitautoren haben; `persons.json` im
Aussagewerk nennt sie mit Kürzel, Name und Rolle. Ein Mitautor trägt selbst
ein, ohne den Warteraum: was er einträgt, gilt als seine Aussage, mit seinem
Namen als Autor. Ein Agent, der für einen Mitautor handelt, tut das nur auf
dessen ausdrückliches Wort und setzt sein Kürzel mit `--as` vor den Befehl:

    aussagewerk --as KÜRZEL ingest AUSSAGEN.jsonl --by KÜRZEL
    aussagewerk --as KÜRZEL ingest AUSSAGEN.jsonl --by KÜRZEL --write

Erst ohne `--write` (die Tür prüft und zeigt, was sie eintragen würde), dann
mit. Jede Zeile der Datei ist eine Aussage im selben Format wie in einer
Liste, nur ohne `label`, `proposed`, `assessment` und `similar`: `text`,
`belege` und/oder `supports`, `origin`. Ohne `--as` handelt die Tür für die
Inhaberin; ein Kürzel, das nicht in `persons.json` steht, weist sie ab.

## lesen

- `aussagewerk ask WORT...` findet Aussagen, die eines der Wörter enthalten
  (am Wortanfang, mit leichten Endungen); `--and` verlangt alle Wörter,
  `--quotes` sucht auch in den Zitaten der Belege.
- `aussagewerk statement show S-12 S-13` zeigt Aussagen mit ihren Belegen.
- `aussagewerk waiting list` zeigt, was im Warteraum liegt;
  `aussagewerk waiting show NAME` eine Liste, wie sie geschrieben ist.

„Keine Treffer“ heißt: nicht gefunden in dem, was durchsucht wurde; es heißt
nicht, dass es das nicht gibt. Eine Aussage immer wörtlich wiedergeben, mit
Kennung und Status: `proposed` vorgeschlagen, `attested` von der Inhaberin
eingetragen und geprüft.

## aufruf

`aussagewerk --help` listet alle Befehle, `aussagewerk BEFEHL --help` ihre
Argumente. Das Aussagewerk liegt, wo das Profil es nennt
(`paths.aussagewerk_store`), solange `--store` nichts anderes sagt.
