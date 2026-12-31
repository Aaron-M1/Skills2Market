"""Skills2Market: find internships and write a resume and cover letter for each one."""
__version__ = "0.1.0"
import os

from skills2market import latex

os.environ.update(latex.ENV)      # every LaTeX run the app starts may read only the files beside the document
