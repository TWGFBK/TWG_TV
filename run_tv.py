#!/usr/bin/env python3
"""
TV Display Application Entry Point
Run this to start the TV display application
"""
from app import init_app

if __name__ == '__main__':
    app = init_app()
    # Run on a different port than the main app (default 8001)
    import os
    port = int(os.getenv('TV_DISPLAY_PORT', '8001'))
    app.run(debug=True, host='0.0.0.0', port=port)

