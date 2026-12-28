"""Template gallery and profile pages for the TemplateFlow Archive."""

__version__ = '0.7.0'

#: Default location of the TemplateFlow Archive's data on S3
S3_BASE_URL = 'https://templateflow.s3.amazonaws.com'
#: The niivue build loaded by profile pages (exact version, ES module from jsDelivr)
NIIVUE_URL = (
    'https://cdn.jsdelivr.net/npm/@niivue/niivue@1.0.0-rc.368/dist/standalone/niivue.webgl2.js'
)
