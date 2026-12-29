"""Pattern-learning layer: learns the *layout* of KICD curriculum designs instead of hard-coding one layout.

Components (all trainable, models are small scikit-learn files kept in models/):
  HeaderModel   header text            -> column role   (strand, substrand, slo, experience, kiq, lessons, other)
  ContentModel  cell content + layout  -> column role   (works with merged/misaligned columns, OCR, missing headers)
  reader        PDF / scanned PDF (OCR) -> table rows
  assemble      rows + roles           -> the same Parsed structure the rest of the module uses
  engine        picks the best parser, scores confidence, remembers every layout it has seen
  train         bootstraps the models from a corpus (and from teacher corrections)
Nothing here invents curriculum content: it only decides which text belongs to which field.
"""
