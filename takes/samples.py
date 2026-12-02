from lessons.sessions import BusinessError


SAMPLE_RATE = 8000


def validate_samples(sample_rate, samples):
    if type(sample_rate) is not int or sample_rate != SAMPLE_RATE:
        raise BusinessError(400, 'invalid_sample_rate', f'sample_rate must be {SAMPLE_RATE} Hz')
    if not isinstance(samples, (list, tuple)) or not samples:
        raise BusinessError(400, 'invalid_samples', 'samples must be a nonempty sequence')
    if any(type(sample) is not int for sample in samples):
        raise BusinessError(400, 'invalid_samples', 'each sample must be an integer')
    return tuple(samples)
