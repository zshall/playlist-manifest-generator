import ssl

try:
    import certifi
except ModuleNotFoundError:
    # The standalone Archive.org script can run with the standard library alone.
    certifi = None


def create_https_context():
    context = ssl.create_default_context()
    # Fresh Windows environments may not have all public roots cached yet.
    if certifi is not None:
        context.load_verify_locations(cafile=certifi.where())
    return context
