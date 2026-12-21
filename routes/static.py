"""
Copyright (C) 2026 ReviveMii Project & TheErrorExe, All rights reserved.

This program is free software: you can redistribute it and/or modify
it under the terms of the GNU General Public License as published by
the Free Software Foundation, either version 3 of the License, or
(at your option) any later version.

This program is distributed in the hope that it will be useful,
but WITHOUT ANY WARRANTY; without even the implied warranty of
MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
GNU General Public License for more details.

You should have received a copy of the GNU General Public License
along with this program.  If not, see <http://www.gnu.org/licenses/>.
"""


import os
from flask import Blueprint, send_from_directory

bp = Blueprint('static_files', __name__)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@bp.route("/crossdomain.xml")
def crossdomain():
    return send_from_directory(ROOT, "crossdomain.xml")


@bp.route("/assets/<path:filename>")
def serve_asset(filename):
    return send_from_directory(os.path.join(ROOT, "assets"), filename)
