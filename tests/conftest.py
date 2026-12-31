"""文字辨識預設會用光所有 CPU，同時跑多個測試檔時反而互相拖慢，所以測試時限制執行緒數。"""
from organizer import vision

_ocr = vision.RapidOCR
vision.RapidOCR = lambda **kw: _ocr(intra_op_num_threads=3)
