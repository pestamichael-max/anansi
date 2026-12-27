"""Curriculum and drill-text generation.

Purpose
    Supply the text for every kind of drill: the graduated key-by-key
    curriculum for learning touch typing, common-word drills, the timed
    baseline test, prose passages, and the adaptive drill that dwells on
    the bigrams a given typist fumbles most.

Design
    The curriculum assumes a QWERTY keyboard and admits keys in pairs,
    one per hand where possible, beginning on the home row -- the order
    customary in touch-typing instruction, which introduces the keys
    nearest the resting fingers first and the far reaches last.

    For a stage, words are drawn from ``COMMON_WORDS`` that use only the
    keys admitted so far.  Where the vocabulary is too thin (the early
    stages), pronounceable-ish pseudo-words are synthesised from the
    admitted keys, weighted toward the stage's newly introduced keys so
    that the new reach is rehearsed most.

    Every generator accepts a ``random.Random`` instance, so tests may
    seed it and obtain reproducible text.

Sources
    * Home-row-first key ordering: conventional touch-typing pedagogy.
    * ``COMMON_WORDS``: a list of very frequent English words assembled
      for this programme from general knowledge of English word
      frequency; it is a plain vocabulary list, not a reproduction of
      any published corpus.
    * ``PASSAGES``: original prose written for Anansi.
"""

import random

HOME_ROW = "asdfjkl;"

#: The curriculum: (title, keys newly introduced at this stage).
#: Each stage's admitted set is the union of its own and all earlier
#: stages' keys.
STAGES = (
  ("Home row", "asdfjkl;"),
  ("E and I", "ei"),
  ("R and U", "ru"),
  ("G and H", "gh"),
  ("T and Y", "ty"),
  ("O and W", "ow"),
  ("C and comma", "c,"),
  ("N and M", "nm"),
  ("Q and P", "qp"),
  ("V and B", "vb"),
  ("X, Z and period", "xz."),
  ("Capitals (Shift)", "ABCDEFGHIJKLMNOPQRSTUVWXYZ"),
  ("Punctuation", "'-?!:\""),
  ("Numerals", "0123456789"),
)

COMMON_WORDS = """
the of and to a in is it you that he was for on are with as his they
be at one have this from or had by hot word but what some we can out
other were all there when up use your how said an each she which do
their time if will way about many then them write would like so these
her long make thing see him two has look more day could go come did
number sound no most people my over know water than call first who may
down side been now find any new work part take get place made live
where after back little only round man year came show every good me
give our under name very through just form sentence great think say
help low line differ turn cause much mean before move right boy old
too same tell does set three want air well also play small end put
home read hand port large spell add even land here must big high such
follow act why ask men change went light kind off need house picture
try us again animal point mother world near build self earth father
head stand own page should country found answer school grow study
still learn plant cover food sun four between state keep eye never
last let thought city tree cross farm hard start might story saw far
sea draw left late run while press close night real life few north
open seem together next white children begin got walk example ease
paper group always music those both mark often letter until mile
river car feet care second book carry took science eat room friend
began idea fish mountain stop once base hear horse cut sure watch
color face wood main enough plain girl usual young ready above ever
red list though feel talk bird soon body dog family direct pose leave
song measure door product black short numeral class wind question
happen complete ship area half rock order fire south problem piece
told knew pass since top whole king space heard best hour better true
during hundred five remember step early hold west ground interest
reach fast verb sing listen six table travel less morning ten simple
several vowel toward war lay against pattern slow center love person
money serve appear road map rain rule govern pull cold notice voice
unit power town fine certain fly fall lead cry dark machine note wait
plan figure star box noun field rest correct able pound done beauty
drive stood contain front teach week final gave green oh quick develop
ocean warm free minute strong special mind behind clear tail produce
fact street inch multiply nothing course stay wheel full force blue
object decide surface deep moon island foot system busy test record
boat common gold possible plane stead dry wonder laugh thousand ago
ran check game shape equate miss brought heat snow tire bring yes
distant fill east paint language among
""".split ()

#: Original short passages for prose practice.
PASSAGES = (
  "A steady hand outruns a hurried one. Strike each key cleanly, keep "
  "your eyes on the screen, and let speed arrive on its own schedule.",
  "The kettle had begun to sing before the bread was sliced, and by the "
  "time the butter softened the whole kitchen smelled of morning.",
  "Every craft rewards the patient apprentice. The first weeks are slow "
  "and awkward, but the fingers remember what the mind keeps asking of "
  "them.",
  "Rain moved across the plain in grey curtains, and the riders turned "
  "their collars up and pressed on toward the lights of the far town.",
  "Measure twice and cut once, the old carpenter said, though he himself "
  "measured three times and still kept a spare board in the truck.",
  "Quiet practice compounds. Ten honest minutes today and ten tomorrow "
  "will carry you further than an hour of frantic effort once a week.",
)

#: Pangrams: sentences using every letter, for the weekly sample.
PANGRAMS = (
  "The quick brown fox jumps over the lazy dog.",
  "Pack my box with five dozen liquor jugs.",
  "Sphinx of black quartz, judge my vow.",
)


def stage_keys (index):
  """Return the set of keys admitted by curriculum stage INDEX (0-based).

  Lowercase letters admitted in earlier stages remain admitted; the
  space bar is always admitted.
  """
  if not 0 <= index < len (STAGES):
    raise IndexError ("no such stage: %d" % index)
  keys = set (" ")
  for _, new in STAGES[: index + 1]:
    keys.update (new)
  return keys


def words_for_keys (keys):
  """Return the common words spellable entirely from KEYS."""
  return [w for w in COMMON_WORDS if set (w) <= keys]


def _pseudo_word (rng, pool, focus):
  """Synthesise one 2--5 letter pseudo-word from POOL.

  About half the letters are drawn from FOCUS (the stage's new keys),
  so that the freshly introduced reach is rehearsed in earnest.
  """
  length = rng.randint (2, 5)
  letters = []
  for _ in range (length):
    source = focus if focus and rng.random () < 0.5 else pool
    letters.append (rng.choice (source))
  return "".join (letters)


def stage_text (index, rng, length=60):
  """Return drill text of about LENGTH characters for stage INDEX.

  Real words are preferred; pseudo-words make up the shortfall when
  fewer than twelve real words are available.  Capital and punctuation
  stages decorate ordinary words with their new characters.
  """
  title, new = STAGES[index]
  keys = stage_keys (index)
  lower_new = [c for c in new if c.islower ()]
  pool = sorted (c for c in keys if c.isalpha () and c.islower ())
  real = words_for_keys (keys)
  out = []
  while len (" ".join (out)) < length:
    if new.isupper ():
      # Capitals stage: capitalise ordinary words.
      word = rng.choice (COMMON_WORDS).capitalize ()
    elif not new.isalpha () and index >= 11:
      # Punctuation and numeral stages: attach a new mark or digit.
      word = rng.choice (COMMON_WORDS) + rng.choice (new)
    elif len (real) >= 12 and rng.random () < 0.7:
      word = rng.choice (real)
    else:
      word = _pseudo_word (rng, pool, lower_new)
      # Comma, semicolon and period ride on the end of a word, as
      # they do in prose, rather than being stranded alone.
      punct = [c for c in new if c in ",.;"]
      if punct and rng.random () < 0.4:
        word += rng.choice (punct)
    out.append (word)
  return " ".join (out)


def common_words_text (rng, count=20):
  """Return COUNT random common words separated by spaces."""
  return " ".join (rng.choice (COMMON_WORDS) for _ in range (count))


def passage_text (rng):
  """Return one prose passage chosen at random."""
  return rng.choice (PASSAGES)


def adaptive_text (weak_bigrams, rng, count=20):
  """Return COUNT words chosen to rehearse WEAK_BIGRAMS.

  WEAK_BIGRAMS is a list of two-character strings, worst first.  Words
  containing any of them are drawn preferentially; if none of the
  common words contains them, falls back to ordinary common words so a
  drill is always produced.
  """
  wanted = [b for b in weak_bigrams if b.strip () and len (b) == 2]
  matches = [w for w in COMMON_WORDS
             if any (b in w for b in wanted)]
  if not matches:
    return common_words_text (rng, count)
  return " ".join (rng.choice (matches) for _ in range (count))


def default_rng ():
  """Return a fresh, unseeded random generator for interactive use."""
  return random.Random ()
