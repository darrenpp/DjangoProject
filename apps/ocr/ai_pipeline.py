import re


OCR_PIPELINE_VERSION = "local-ai-ocr-2026.1"
AUTO_IMPORT_THRESHOLD = 0.92

FORM_TEMPLATE_SCHEMAS = {
    "NC1": {"required": ("applicant_name", "date_of_birth", "contact_number"), "template": "nursing-provisional"},
    "NC2": {"required": ("applicant_name", "date_of_birth", "registration_number", "contact_number"), "template": "nursing-full-licence"},
    "NC3": {"required": ("applicant_name", "registration_number"), "template": "nursing-renewal"},
    "NC6": {"required": ("applicant_name", "employer_name"), "template": "nursing-competency"},
    "MD1": {"required": ("applicant_name", "registration_number"), "template": "medical-initial-registration"},
    "MD2": {"required": ("applicant_name", "registration_number"), "template": "medical-renewal"},
    "HEO1": {"required": ("applicant_name", "registration_number"), "template": "heo-registration"},
    "CHW1": {"required": ("applicant_name", "registration_number"), "template": "chw-registration"},
    "MBSP": {"required": ("applicant_name", "registration_number"), "template": "medical-specialist"},
    "MBRN": {"required": ("applicant_name", "registration_number"), "template": "medical-board-renewal"},
    "MBAC": {"required": ("applicant_name",), "template": "medical-facility-accreditation"},
    "MBPF": {"required": ("applicant_name",), "template": "medical-private-facility"},
    "MBTC": {"required": ("applicant_name",), "template": "medical-training-college"},
    "MEDICAL_BOARD": {"required": ("applicant_name", "registration_number"), "template": "medical-generic"},
}

MANDATORY_HUMAN_REVIEW_FIELDS = {
    "applicant_signature",
    "reviewer_signature",
    "registration_number",
    "licence_number",
}


def _normalise(value):
    return " ".join(re.findall(r"[a-z0-9@.+/-]+", str(value or "").lower()))


def preprocess_form_image(image):
    """Crop, deskew, reduce shadows and improve contrast using local OpenCV."""
    import cv2
    import numpy as np
    from PIL import Image

    rgb = np.array(image.convert("RGB"))
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    metadata = {
        "cropped": False,
        "deskew_degrees": 0.0,
        "shadow_reduction": True,
        "contrast_enhancement": True,
    }

    # Crop broad camera borders while retaining the complete paper form.
    _, paper_mask = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    contours, _ = cv2.findContours(paper_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if contours:
        largest = max(contours, key=cv2.contourArea)
        x, y, width, height = cv2.boundingRect(largest)
        coverage = (width * height) / max(gray.shape[0] * gray.shape[1], 1)
        if coverage >= 0.60:
            gray = gray[y:y + height, x:x + width]
            metadata["cropped"] = True

    # Estimate a conservative skew angle from printed lines and characters.
    inverted = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)[1]
    coordinates = np.column_stack(np.where(inverted > 0))
    if len(coordinates) > 100:
        angle = cv2.minAreaRect(coordinates)[-1]
        angle = -(90 + angle) if angle < -45 else -angle
        if 0.2 <= abs(angle) <= 7:
            height, width = gray.shape[:2]
            matrix = cv2.getRotationMatrix2D((width / 2, height / 2), angle, 1.0)
            gray = cv2.warpAffine(
                gray,
                matrix,
                (width, height),
                flags=cv2.INTER_CUBIC,
                borderMode=cv2.BORDER_REPLICATE,
            )
            metadata["deskew_degrees"] = round(float(angle), 2)

    background = cv2.medianBlur(cv2.dilate(gray, np.ones((7, 7), np.uint8)), 31)
    shadow_reduced = cv2.divide(gray, background, scale=255)
    enhanced = cv2.createCLAHE(clipLimit=1.8, tileGridSize=(8, 8)).apply(shadow_reduced)
    enhanced = cv2.fastNlMeansDenoising(enhanced, None, 7, 7, 21)
    return Image.fromarray(enhanced).convert("RGB"), metadata


def build_field_confidences(fields, ocr_result, average_confidence):
    """Estimate confidence for each mapped field from overlapping OCR tokens."""
    detected = [
        (_normalise(item[1]), float(item[2]))
        for item in (ocr_result or [])
        if len(item) > 2 and isinstance(item[2], (int, float)) and _normalise(item[1])
    ]
    confidences = {}
    for field_name, field_value in (fields or {}).items():
        value_tokens = set(_normalise(field_value).split())
        matches = []
        for text, confidence in detected:
            text_tokens = set(text.split())
            if value_tokens and len(value_tokens & text_tokens) / len(value_tokens) >= 0.5:
                matches.append(confidence)
        confidence = max(matches) if matches else max(float(average_confidence or 0) * 0.65, 0)
        confidences[field_name] = round(min(confidence, 1), 4)
    return confidences


def evaluate_import_readiness(form_type, fields, field_confidences, review_status):
    schema = FORM_TEMPLATE_SCHEMAS.get(form_type)
    required_fields = schema.get("required", ()) if schema else ()
    missing = [field for field in required_fields if not fields.get(field)]
    low_confidence = [
        field for field in required_fields
        if float(field_confidences.get(field, 0)) < AUTO_IMPORT_THRESHOLD
    ]
    mandatory_review = sorted(MANDATORY_HUMAN_REVIEW_FIELDS & set(fields))
    ready = (
        schema is not None
        and
        review_status == "corrected"
        and not missing
        and not low_confidence
    )
    return {
        "ready": ready,
        "threshold": AUTO_IMPORT_THRESHOLD,
        "missing_required_fields": missing,
        "low_confidence_fields": low_confidence,
        "mandatory_human_review_fields": mandatory_review,
    }
