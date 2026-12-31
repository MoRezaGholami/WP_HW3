from PIL import Image, UnidentifiedImageError
from rest_framework.exceptions import ValidationError

MIN_AD_IMAGES = 1
MAX_AD_IMAGES = 10
MAX_IMAGE_BYTES = 200_000_000
ALLOWED_IMAGE_FORMATS = {'JPEG', 'PNG', 'WEBP'}


def inspect_uploaded_image(uploaded_file):
    size = uploaded_file.size
    if size <= 0:
        raise ValidationError({'images': ['Image file is empty.']})
    if size > MAX_IMAGE_BYTES:
        raise ValidationError(
            {'images': ['Each image must be at most 200000000 bytes.']}
        )

    uploaded_file.seek(0)
    try:
        with Image.open(uploaded_file) as image:
            image.verify()
            image_format = image.format
    except (UnidentifiedImageError, OSError, ValueError):
        raise ValidationError(
            {'images': ['Image format must be JPEG, PNG, or WebP.']}
        )
    finally:
        uploaded_file.seek(0)

    if image_format not in ALLOWED_IMAGE_FORMATS:
        raise ValidationError(
            {'images': ['Image format must be JPEG, PNG, or WebP.']}
        )
    return size


def validate_image_set(files, existing_sizes=None):
    existing_sizes = existing_sizes or []
    total_count = len(existing_sizes) + len(files)
    if total_count < MIN_AD_IMAGES or total_count > MAX_AD_IMAGES:
        raise ValidationError({'images': ['Each ad must have between 1 and 10 images.']})

    new_sizes = [inspect_uploaded_image(uploaded) for uploaded in files]
    total_size = sum(existing_sizes) + sum(new_sizes)
    if total_size > MAX_IMAGE_BYTES:
        raise ValidationError(
            {'images': ['Total image size for an ad must be at most 200000000 bytes.']}
        )
    return new_sizes
