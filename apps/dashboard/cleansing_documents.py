"""Local PDF text/OCR extraction. Uploaded text is evidence, never instructions."""
import io
import shutil
from functools import lru_cache
from pathlib import Path
from django.conf import settings
from PIL import Image


@lru_cache(maxsize=1)
def reader():
    import easyocr
    folder=Path(getattr(settings,'CLEANSING_OCR_MODEL_DIR',Path.home()/'.EasyOCR'/'model'))
    return easyocr.Reader(['en'],gpu=False,model_storage_directory=str(folder),download_enabled=False,verbose=False)


def extract(data):
    pages=[];notes=[]
    def ocr(image):
        if image.width*image.height>20000000:raise ValueError('Image dimensions exceed the extraction limit.')
        import numpy as np
        image=image.convert('RGB');image.thumbnail((1600,1600))
        return '\n'.join(reader().readtext(np.asarray(image),detail=0,paragraph=True))[:20000]
    try:
        if data.startswith(b'%PDF'):
            import fitz
            with fitz.open(stream=data,filetype='pdf') as document:
                if document.is_encrypted:raise ValueError('Encrypted PDF requires manual evidence review.')
                for i in range(min(3,len(document))):
                    page=document[i];text=page.get_text()[:20000];method='PDF text'
                    if not text.strip():
                        if page.rect.width*page.rect.height>8000000:raise ValueError('PDF page dimensions exceed extraction limit.')
                        pix=page.get_pixmap(matrix=fitz.Matrix(1.3,1.3));text=ocr(Image.open(io.BytesIO(pix.tobytes('png'))));method='Local OCR'
                    pages.append({'page':i+1,'text':text,'method':method})
                if len(document)>3:notes.append('Only the first three pages were extracted. Supply the relevant pages separately for additional evidence.')
        else:
            with Image.open(io.BytesIO(data)) as image:
                pages.append({'page':1,'text':ocr(image),'method':'Local OCR'})
    except Exception as error:
        notes.append('Extraction incomplete ('+type(error).__name__+'). Source file retained for manual review; no values were invented.')
    return pages,' '.join(notes)[:255]
