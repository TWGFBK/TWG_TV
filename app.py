from flask import Flask, render_template, jsonify, request, redirect, url_for, session
from zoneinfo import ZoneInfo
import os
import sys
from datetime import datetime, timezone
from functools import wraps

# Handle imports - support both package and direct execution
try:
    from . import db
except ImportError:
    # If running directly, add parent directory to path and import db
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import db

# Get the directory where this file is located
BASE_DIR = os.path.dirname(os.path.abspath(__file__))

app = Flask(__name__,
            template_folder=os.path.join(BASE_DIR, 'templates'),
            static_folder=os.path.join(BASE_DIR, 'static'))
app.secret_key = os.getenv('SECRET_KEY', 'dev-secret-tv-display')

# Configure session to be permanent
app.config['PERMANENT_SESSION_LIFETIME'] = 86400 * 30  # 30 days

# Local timezone for displaying timestamps (default Europe/Helsinki)
LOCAL_TZ = ZoneInfo(os.getenv('LOCAL_TZ', 'Europe/Helsinki'))

# Jinja filter to format datetimes in local timezone
@app.template_filter('format_local')
def format_local(value, fmt='%Y-%m-%d %H:%M'):
    try:
        if value is None:
            return ''
        # Treat naive datetimes as UTC
        if getattr(value, 'tzinfo', None) is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone(LOCAL_TZ).strftime(fmt)
    except (AttributeError, ValueError, TypeError):
        return str(value) if value else ''

def login_required(f):
    """Decorator to require login for routes"""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'user_id' not in session:
            # Redirect to login with next parameter to return after login
            from urllib.parse import urlencode
            login_url = url_for('login')
            next_url = request.url
            return redirect(f"{login_url}?{urlencode({'next': next_url})}")
        return f(*args, **kwargs)
    return decorated_function

@app.route('/login', methods=['GET', 'POST'])
def login():
    """Login page for TV display"""
    if request.method == 'POST':
        user_id = request.form.get('id', '').strip()
        password = request.form.get('password', '').strip()
        
        if not user_id or not password:
            return render_template('login.html', error='ID och lösenord krävs')
        
        if not user_id.isdigit() or len(user_id) != 4:
            return render_template('login.html', error='ID måste vara 4 siffror')
        
        user = db.sql_one("SELECT id, password, first_name, last_name, is_md FROM users WHERE id = %s", user_id)
        if not user or user[1] != password:
            return render_template('login.html', error='Ogiltiga inloggningsuppgifter')
        
        session['user_id'] = user[0]
        session['first_name'] = user[2] or 'Användare'
        session['last_name'] = user[3] or ''
        session['is_md'] = user[4] or False
        session.permanent = True
        
        # Redirect to index or return to requested page
        next_page = request.args.get('next', url_for('index'))
        return redirect(next_page)
    
    # GET request - show login page
    if 'user_id' in session:
        return redirect(url_for('index'))
    return render_template('login.html')

@app.route('/logout')
def logout():
    """Logout and clear session"""
    session.clear()
    return redirect(url_for('login'))

@app.route('/')
@login_required
def index():
    """List all available departments for TV display - only departments user is part of"""
    # Get all departments the user is associated with, regardless of MD status
    user_id = session['user_id']
    departments = db.sql_all("""
        SELECT d.code, d.name 
        FROM departments d
        JOIN user_departments ud ON d.id = ud.department_id
        WHERE ud.user_id = %s
        ORDER BY ud.number NULLS LAST, d.name
    """, user_id)
    
    return render_template('index.html', departments=departments)

@app.route('/<department_code>')
@login_required
def tv_display(department_code):
    """TV display for department-specific active alarms and attendance"""
    # Get department info
    department = db.sql_one("SELECT id, code, name FROM departments WHERE code = %s", department_code)
    if not department:
        return "Department not found", 404
    
    # Check if user has access to this department
    # All users (including MD) can only access departments they're part of
    user_id = session['user_id']
    has_access = db.sql_one("""
        SELECT 1 FROM user_departments 
        WHERE user_id = %s AND department_id = %s
    """, user_id, department[0])
    if not has_access:
        return "Access denied", 403
    
    # Get active alarms - all users see alarms involving the department they're viewing
    # This allows them to see all other departments involved in those same alarms
    alarms = db.sql_all("""
        SELECT DISTINCT a.id, a.description, a.occurred_at, a.kind,
               a.alarm_type, a.what, a.where_location, a.who_called
        FROM alarms a
        JOIN alarm_departments ad ON a.id = ad.alarm_id
        WHERE ad.department_id = %s 
        AND a.occurred_at <= now()
        AND ad.ended_at IS NULL
        ORDER BY a.occurred_at DESC
    """, department[0])
    
    # If no active alarms, get statistics and recent alarms
    recent_alarms = []
    stats = {}
    if not alarms:
        # Get last 5 alarms for this department (only real alarms)
        # Exclude alarms containing: "Lyfthjälp", "Insats", "Första insats" (case-insensitive)
        recent_alarms = db.sql_all("""
            SELECT a.id, a.description, a.occurred_at, a.kind,
                   a.alarm_type, a.what, a.where_location, a.who_called,
                   MIN(ad.ended_at) as ended_at
            FROM alarms a
            JOIN alarm_departments ad ON a.id = ad.alarm_id
            WHERE ad.department_id = %s
            AND a.kind = 'real'
            AND (
                COALESCE(a.description, '') NOT ILIKE '%%Lyfthjälp%%'
                AND COALESCE(a.description, '') NOT ILIKE '%%Insats%%'
                AND COALESCE(a.description, '') NOT ILIKE '%%Första insats%%'
                AND COALESCE(a.alarm_type, '') NOT ILIKE '%%Lyfthjälp%%'
                AND COALESCE(a.alarm_type, '') NOT ILIKE '%%Insats%%'
                AND COALESCE(a.alarm_type, '') NOT ILIKE '%%Första insats%%'
                AND COALESCE(a.what, '') NOT ILIKE '%%Lyfthjälp%%'
                AND COALESCE(a.what, '') NOT ILIKE '%%Insats%%'
                AND COALESCE(a.what, '') NOT ILIKE '%%Första insats%%'
            )
            GROUP BY a.id, a.description, a.occurred_at, a.kind,
                     a.alarm_type, a.what, a.where_location, a.who_called
            ORDER BY a.occurred_at DESC
            LIMIT 5
        """, department[0])
        
        # Get statistics: alarms this year and this month
        current_year = datetime.now().year
        current_month = datetime.now().month
        
        stats['this_year'] = db.sql_one("""
            SELECT COUNT(DISTINCT a.id)
            FROM alarms a
            JOIN alarm_departments ad ON a.id = ad.alarm_id
            WHERE ad.department_id = %s
            AND a.kind = 'real'
            AND EXTRACT(YEAR FROM a.occurred_at) = %s
        """, department[0], current_year)[0] or 0
        
        # Calculate average people per alarm for this department this year
        # This counts total attendance records divided by total alarms
        avg_people_result = db.sql_one("""
            SELECT 
                CASE 
                    WHEN COUNT(DISTINCT a.id) > 0 
                    THEN ROUND(COUNT(att.id)::NUMERIC / COUNT(DISTINCT a.id), 1)
                    ELSE 0
                END as avg_people
            FROM alarms a
            JOIN alarm_departments ad ON a.id = ad.alarm_id
            LEFT JOIN attendance att ON a.id = att.alarm_id AND ad.department_id = att.department_id
            WHERE ad.department_id = %s
            AND a.kind = 'real'
            AND EXTRACT(YEAR FROM a.occurred_at) = %s
        """, department[0], current_year)
        stats['avg_people_per_alarm'] = avg_people_result[0] if avg_people_result else 0
        
        # Get monthly breakdown for the current year for graph - include all 12 months (only real alarms)
        monthly_data = db.sql_all("""
            SELECT EXTRACT(MONTH FROM a.occurred_at)::INTEGER as month,
                   COUNT(DISTINCT a.id) as count
            FROM alarms a
            JOIN alarm_departments ad ON a.id = ad.alarm_id
            WHERE ad.department_id = %s
            AND a.kind = 'real'
            AND EXTRACT(YEAR FROM a.occurred_at) = %s
            GROUP BY EXTRACT(MONTH FROM a.occurred_at)
            ORDER BY month
        """, department[0], current_year)
        
        # Create a dictionary for quick lookup
        monthly_dict = {row[0]: row[1] for row in monthly_data}
        
        # Build array with all 12 months, using 0 for months with no alarms
        stats['monthly_breakdown'] = []
        for month in range(1, 13):
            count = monthly_dict.get(month, 0)
            stats['monthly_breakdown'].append((month, count))
    
    if not alarms:
        current_year = datetime.now().year
        return render_template('tv_display.html', 
                             department={'name': department[2]}, 
                             alarms=[], 
                             involved_departments=[],
                             LOCAL_TZ=LOCAL_TZ, 
                             attendance={},
                             recent_alarms=recent_alarms,
                             stats=stats,
                             current_year=current_year,
                             role_counts={})
    
    # Get all departments involved in these alarms
    alarm_ids = [alarm[0] for alarm in alarms]  # Keep as UUID, not string
    
    # All users can see all departments involved in the alarms
    other_departments = []  # Initialize for all users
    # Use IN clause with proper parameter handling
    if alarm_ids:
        # Create placeholders for IN clause
        placeholders = ','.join(['%s'] * len(alarm_ids))
        all_involved_departments = db.sql_all(f"""
            SELECT DISTINCT d.id, d.code, d.name
            FROM departments d
            JOIN alarm_departments ad ON d.id = ad.department_id
            WHERE ad.alarm_id IN ({placeholders})
            AND ad.ended_at IS NULL
            ORDER BY d.name
        """, *alarm_ids)
    else:
        all_involved_departments = []
    
    # Separate primary department (the one being viewed) from others
    primary_department = department
    # Filter out the primary department - compare by ID
    # Ensure primary department is in the list (it should be, but add it if missing)
    primary_in_list = any(dept[0] == department[0] for dept in all_involved_departments)
    if not primary_in_list:
        all_involved_departments.append(department)
    
    other_departments = [dept for dept in all_involved_departments if dept[0] != department[0]]
    involved_departments = [primary_department]  # Only show primary department in full
    
    # Get combined attendance and responses data for all involved departments
    attendance_by_alarm = {}
    for alarm in alarms:
        alarm_id_str = str(alarm[0])
        attendance_by_alarm[alarm_id_str] = {}
        
        for dept in involved_departments:
            dept_code_str = dept[1]
            
            # Get attendance data (people who actually arrived)
            dept_attendance = db.sql_all("""
                SELECT u.first_name, u.last_name, a.eta, a.attended_at, a.comment, ud.number, u.is_rd, u.is_chafoer
                FROM attendance a
                JOIN users u ON a.user_id = u.id
                LEFT JOIN user_departments ud ON a.user_id = ud.user_id AND a.department_id = ud.department_id
                WHERE a.alarm_id = %s AND a.department_id = %s
                ORDER BY a.attended_at DESC NULLS LAST, u.first_name
            """, alarm[0], dept[0])
            
            # Get responses data (people who said they're coming)
            dept_responses = db.sql_all("""
                SELECT u.first_name, u.last_name, ar.eta, ar.responded_at, ar.comment, ud.number, u.is_rd, u.is_chafoer
                FROM alarm_responses ar
                JOIN users u ON ar.user_id = u.id
                LEFT JOIN user_departments ud ON ar.user_id = ud.user_id AND ar.department_id = ud.department_id
                WHERE ar.alarm_id = %s AND ar.department_id = %s AND ar.is_attending = true
                ORDER BY ar.responded_at DESC NULLS LAST, u.first_name
            """, alarm[0], dept[0])
            
            # Combine both datasets
            all_attendees = []
            
            # Add attendance records (people who actually arrived)
            for record in dept_attendance:
                # If they have attended_at, they're definitely on site (eta_future = False)
                if record[3]:  # attended_at is set
                    eta_future = False
                elif record[2]:  # Has ETA but no attended_at yet
                    # Compare in local timezone
                    if record[2].tzinfo is None:
                        # Naive datetime - assume it's in local timezone
                        eta_local = record[2].replace(tzinfo=LOCAL_TZ)
                    else:
                        # Convert to local timezone for comparison
                        eta_local = record[2].astimezone(LOCAL_TZ)
                    now_local = datetime.now(LOCAL_TZ)
                    eta_future = eta_local > now_local
                else:
                    eta_future = False
                all_attendees.append({
                    'first_name': record[0],
                    'last_name': record[1],
                    'eta': record[2],
                    'attended_at': record[3],
                    'comment': record[4],
                    'eta_future': eta_future,
                    'department_number': record[5],
                    'is_rd': record[6],
                    'is_chafoer': record[7]
                })
            
            # Add response records (people who said they're coming, avoid duplicates)
            for record in dept_responses:
                # Check if user already exists in attendance
                user_exists = False
                for existing in all_attendees:
                    if existing['first_name'] == record[0] and existing['last_name'] == record[1]:
                        user_exists = True
                        break
                
                if not user_exists:
                    # These people haven't arrived yet, so check if ETA is in the future
                    if record[2]:
                        # Compare in local timezone
                        if record[2].tzinfo is None:
                            # Naive datetime - assume it's in local timezone
                            eta_local = record[2].replace(tzinfo=LOCAL_TZ)
                        else:
                            # Convert to local timezone for comparison
                            eta_local = record[2].astimezone(LOCAL_TZ)
                        now_local = datetime.now(LOCAL_TZ)
                        eta_future = eta_local > now_local
                    else:
                        # No ETA means they're still coming (future)
                        eta_future = True
                    all_attendees.append({
                        'first_name': record[0],
                        'last_name': record[1],
                        'eta': record[2],
                        'attended_at': None,  # They haven't arrived yet
                        'comment': record[4],
                        'eta_future': eta_future,
                        'department_number': record[5],
                        'is_rd': record[6],
                        'is_chafoer': record[7]
                    })
            
            # Sort: "På plats" entries ALWAYS on top, followed by lowest countdown
            # People who have arrived (attended_at) or have past ETAs are "på plats" and go to the top
            # People with future ETAs are sorted by time remaining (shortest first = lowest countdown)
            # People without ETAs go to the bottom
            def sort_key(person):
                # Check if person is "på plats" (has arrived or has past ETA)
                is_on_site = person['attended_at'] or (person['eta'] and not person['eta_future'])
                
                if is_on_site:
                    # "På plats" entries always go to top (priority -1)
                    # Within "på plats" group, maintain current order (they're already on site)
                    return (-1, 0)
                elif person['eta'] and person['eta_future']:
                    # Has future ETA - sort by time remaining (shortest first = lowest countdown)
                    # Calculate time remaining in seconds
                    if person['eta'].tzinfo is None:
                        now = datetime.now()
                        time_remaining = (person['eta'] - now).total_seconds()
                    else:
                        now = datetime.now(timezone.utc)
                        time_remaining = (person['eta'] - now).total_seconds()
                    # Use 0 to sort after "på plats" entries, ascending by time remaining (lowest first)
                    return (0, time_remaining)
                else:
                    # No ETA - go to bottom
                    return (9999999998, 0)
            
            all_attendees.sort(key=sort_key)
            
            attendance_by_alarm[alarm_id_str][dept_code_str] = all_attendees
    
    # Calculate role counts for each alarm and department
    role_counts_by_alarm = {}
    for alarm in alarms:
        alarm_id_str = str(alarm[0])
        role_counts_by_alarm[alarm_id_str] = {}
        
        for dept in involved_departments:
            dept_code_str = dept[1]
            attendees = attendance_by_alarm.get(alarm_id_str, {}).get(dept_code_str, [])
            
            # Count RD and C
            rd_count = sum(1 for person in attendees if person.get('is_rd'))
            chafoer_count = sum(1 for person in attendees if person.get('is_chafoer'))
            
            role_counts_by_alarm[alarm_id_str][dept_code_str] = {
                'rd_count': rd_count,
                'chafoer_count': chafoer_count
            }
    
    # Get comments for all alarms and departments
    comments_by_alarm = {}
    for alarm in alarms:
        alarm_id_str = str(alarm[0])
        comments_by_alarm[alarm_id_str] = {}
        
        for dept in involved_departments:
            dept_code_str = dept[1]
            
            # Get comments (responses with comments) for this alarm and department
            dept_comments = db.sql_all("""
                SELECT u.first_name, u.last_name, ar.responded_at, ar.comment, ar.is_attending, u.is_rd, u.is_chafoer
                FROM alarm_responses ar
                JOIN users u ON ar.user_id = u.id
                WHERE ar.alarm_id = %s AND ar.department_id = %s 
                AND ar.comment IS NOT NULL AND ar.comment != ''
                ORDER BY ar.responded_at ASC
            """, alarm[0], dept[0])
            
            comments_list = []
            for record in dept_comments:
                comments_list.append({
                    'first_name': record[0],
                    'last_name': record[1],
                    'responded_at': record[2],
                    'comment': record[3],
                    'is_attending': record[4],
                    'is_rd': record[5],
                    'is_chafoer': record[6]
                })
            
            comments_by_alarm[alarm_id_str][dept_code_str] = comments_list
    
    # Calculate counts for other departments (for all users)
    other_dept_counts_by_alarm = {}
    # Debug: uncomment to troubleshoot
    # import sys
    # print(f"DEBUG: other_departments={other_departments}, len={len(other_departments) if other_departments else 0}", file=sys.stderr)
    if other_departments and len(other_departments) > 0:
        for alarm in alarms:
            alarm_id_str = str(alarm[0])
            other_dept_counts_by_alarm[alarm_id_str] = {}
            
            for other_dept in other_departments:
                dept_code_str = other_dept[1]
                
                # Get attendance data (people who actually arrived) - include user_id for deduplication
                dept_attendance = db.sql_all("""
                    SELECT a.user_id, a.eta, a.attended_at, u.is_rd
                    FROM attendance a
                    JOIN users u ON a.user_id = u.id
                    WHERE a.alarm_id = %s AND a.department_id = %s
                """, alarm[0], other_dept[0])
                
                # Get responses data (people who said they're coming) - include user_id for deduplication
                dept_responses = db.sql_all("""
                    SELECT ar.user_id, ar.eta, u.is_rd
                    FROM alarm_responses ar
                    JOIN users u ON ar.user_id = u.id
                    WHERE ar.alarm_id = %s AND ar.department_id = %s AND ar.is_attending = true
                """, alarm[0], other_dept[0])
                
                # Track users we've seen (to avoid double counting)
                processed_user_ids = set()
                on_site_count = 0
                incoming_count = 0
                rd_count = 0
                
                # Process attendance records
                # Only count as "on site" if they actually have attended_at set
                # If they only have an ETA, check if it's in the past
                import sys
                for record in dept_attendance:
                    user_id = record[0]
                    if user_id not in processed_user_ids:
                        processed_user_ids.add(user_id)
                        eta = record[1]  # ETA
                        attended_at = record[2]  # attended_at
                        
                        print(f"DEBUG other_dept {dept_code_str} attendance: user_id={user_id}, eta={eta}, attended_at={attended_at}", file=sys.stderr)
                        
                        # They're on site if:
                        # 1. They have attended_at set AND (no ETA OR ETA is in the past), OR
                        # 2. They have an ETA that is NOT in the future (even without attended_at)
                        is_on_site = False
                        if eta:
                            # Check if ETA is in the past
                            if eta.tzinfo is None:
                                eta_local = eta.replace(tzinfo=LOCAL_TZ)
                            else:
                                eta_local = eta.astimezone(LOCAL_TZ)
                            now_local = datetime.now(LOCAL_TZ)
                            is_on_site = eta_local <= now_local
                            print(f"DEBUG: user_id={user_id} eta_local={eta_local}, now_local={now_local}, is_on_site={is_on_site}", file=sys.stderr)
                            # If ETA is in the future, they're NOT on site, even if attended_at is set
                            if not is_on_site:
                                print(f"DEBUG: user_id={user_id} has future ETA - counting as incoming (ignoring attended_at)", file=sys.stderr)
                        elif attended_at:
                            # No ETA but has attended_at - definitely on site
                            is_on_site = True
                            print(f"DEBUG: user_id={user_id} is on site because attended_at is set and no ETA", file=sys.stderr)
                        else:
                            print(f"DEBUG: user_id={user_id} has no eta and no attended_at - counting as incoming", file=sys.stderr)
                        
                        if is_on_site:
                            on_site_count += 1
                            print(f"DEBUG: user_id={user_id} counted as ON SITE (total on_site={on_site_count})", file=sys.stderr)
                        else:
                            incoming_count += 1
                            print(f"DEBUG: user_id={user_id} counted as INCOMING (total incoming={incoming_count})", file=sys.stderr)
                        
                        if record[3]:  # is_rd
                            rd_count += 1
                
                # Process response records - only count if not already in attendance
                for record in dept_responses:
                    user_id = record[0]
                    if user_id not in processed_user_ids:
                        # This person is coming but hasn't arrived yet
                        # Check if they have a future ETA
                        eta = record[1]
                        print(f"DEBUG other_dept {dept_code_str} response: user_id={user_id}, eta={eta}", file=sys.stderr)
                        if eta:
                            # Compare in local timezone
                            if eta.tzinfo is None:
                                # Naive datetime - assume it's in local timezone
                                eta_local = eta.replace(tzinfo=LOCAL_TZ)
                            else:
                                # Convert to local timezone for comparison
                                eta_local = eta.astimezone(LOCAL_TZ)
                            now_local = datetime.now(LOCAL_TZ)
                            eta_future = eta_local > now_local
                            print(f"DEBUG: user_id={user_id} response eta_local={eta_local}, now_local={now_local}, eta_future={eta_future}", file=sys.stderr)
                        else:
                            eta_future = True  # No ETA means they're still coming
                            print(f"DEBUG: user_id={user_id} response has no eta - counting as incoming", file=sys.stderr)
                        
                        if eta_future:
                            incoming_count += 1
                            print(f"DEBUG: user_id={user_id} response counted as INCOMING (total incoming={incoming_count})", file=sys.stderr)
                        else:
                            # Past ETA but no attendance record - count as on-site
                            on_site_count += 1
                            print(f"DEBUG: user_id={user_id} response counted as ON SITE (total on_site={on_site_count})", file=sys.stderr)
                        if record[2]:  # is_rd
                            rd_count += 1
                        processed_user_ids.add(user_id)  # Mark as processed
                
                print(f"DEBUG other_dept {dept_code_str} FINAL: on_site={on_site_count}, incoming={incoming_count}, rd={rd_count}", file=sys.stderr)
                other_dept_counts_by_alarm[alarm_id_str][dept_code_str] = {
                    'code': other_dept[1],  # Department code (e.g., "DEPT01")
                    'name': other_dept[2],  # Full name (for reference)
                    'incoming': incoming_count,
                    'on_site': on_site_count,
                    'rd_count': rd_count
                }
    else:
        other_dept_counts_by_alarm = {}
    
    return render_template('tv_display.html', 
                         department={'name': department[2]}, 
                         alarms=alarms, 
                         involved_departments=involved_departments, 
                         attendance=attendance_by_alarm,
                         comments=comments_by_alarm,
                         role_counts=role_counts_by_alarm,
                         other_dept_counts=other_dept_counts_by_alarm,
                         LOCAL_TZ=LOCAL_TZ)

@app.route('/api/responses/<alarm_id>')
@login_required
def get_responses_data(alarm_id):
    """Get all responses (comments) for an alarm - public API for TV display"""
    # Get all responses (both attending and non-attending)
    responses_data = db.sql_all("""
        SELECT ar.user_id, ar.responded_at, ar.comment, ar.is_attending, ar.eta, ar.department_id, 
               u.phone, u.first_name, u.last_name, u.is_rd, u.is_chafoer, d.code, d.name
        FROM alarm_responses ar
        JOIN users u ON ar.user_id = u.id
        JOIN departments d ON ar.department_id = d.id
        WHERE ar.alarm_id = %s
        ORDER BY ar.responded_at
    """, alarm_id)
    
    result = []
    for row in responses_data:
        user_id, responded_at, comment, is_attending, eta, department_id, phone, first_name, last_name, is_rd, is_chafoer, dept_code, dept_name = row
        
        # Format name as "FirstName L." (first letter of last name)
        last_initial = last_name[0] + '.' if last_name else ''
        display_name = f"{first_name} {last_initial}".strip()
        
        # Add RD status
        rd_status = ' (RD)' if is_rd else ''
        chafoer_status = ' (C)' if is_chafoer else ''
        display_name = f"{display_name}{rd_status}{chafoer_status}"
        
        result.append({
            'user_id': user_id,
            'responded_at': responded_at.isoformat() if responded_at else None,
            'comment': comment,
            'is_attending': is_attending,
            'eta': eta.isoformat() if eta else None,
            'department_id': department_id,
            'phone': phone,  # TV display can show phone numbers
            'display_name': display_name,
            'department_code': dept_code,
            'department_name': dept_name
        })
    
    return jsonify(result)

@app.route('/api/tv-display/<department_code>')
@login_required
def api_tv_display(department_code):
    """API endpoint for TV display AJAX updates"""
    # Get department info
    department = db.sql_one("SELECT id, code, name FROM departments WHERE code = %s", department_code)
    if not department:
        return jsonify({'error': 'Department not found'}), 404
    
    # Check access
    user_id = session['user_id']
    has_access = db.sql_one("""
        SELECT 1 FROM user_departments 
        WHERE user_id = %s AND department_id = %s
    """, user_id, department[0])
    if not has_access:
        return jsonify({'error': 'Access denied'}), 403
    
    # Get active alarms
    alarms = db.sql_all("""
        SELECT DISTINCT a.id, a.description, a.occurred_at, a.kind,
               a.alarm_type, a.what, a.where_location, a.who_called
        FROM alarms a
        JOIN alarm_departments ad ON a.id = ad.alarm_id
        WHERE ad.department_id = %s 
        AND a.occurred_at <= now()
        AND ad.ended_at IS NULL
        ORDER BY a.occurred_at DESC
    """, department[0])
    
    # If no active alarms, return empty
    if not alarms:
        return jsonify({
            'alarms': [],
            'attendance': {},
            'comments': {},
            'role_counts': {},
            'other_dept_counts': {}
        })
    
    # Get all departments involved
    alarm_ids = [alarm[0] for alarm in alarms]
    placeholders = ','.join(['%s'] * len(alarm_ids))
    all_involved_departments = db.sql_all(f"""
        SELECT DISTINCT d.id, d.code, d.name
        FROM departments d
        JOIN alarm_departments ad ON d.id = ad.department_id
        WHERE ad.alarm_id IN ({placeholders})
        AND ad.ended_at IS NULL
        ORDER BY d.name
    """, *alarm_ids)
    
    # Primary department
    primary_department = department
    involved_departments = [primary_department]
    other_departments = [dept for dept in all_involved_departments if dept[0] != department[0]]
    
    # Get attendance data
    attendance_by_alarm = {}
    for alarm in alarms:
        alarm_id_str = str(alarm[0])
        attendance_by_alarm[alarm_id_str] = {}
        
        for dept in involved_departments:
            dept_code_str = dept[1]
            
            # Get attendance
            dept_attendance = db.sql_all("""
                SELECT u.first_name, u.last_name, a.eta, a.attended_at, a.comment, ud.number, u.is_rd, u.is_chafoer
                FROM attendance a
                JOIN users u ON a.user_id = u.id
                LEFT JOIN user_departments ud ON a.user_id = ud.user_id AND a.department_id = ud.department_id
                WHERE a.alarm_id = %s AND a.department_id = %s
                ORDER BY a.attended_at DESC NULLS LAST, u.first_name
            """, alarm[0], dept[0])
            
            # Get responses
            dept_responses = db.sql_all("""
                SELECT u.first_name, u.last_name, ar.eta, ar.responded_at, ar.comment, ud.number, u.is_rd, u.is_chafoer
                FROM alarm_responses ar
                JOIN users u ON ar.user_id = u.id
                LEFT JOIN user_departments ud ON ar.user_id = ud.user_id AND ar.department_id = ud.department_id
                WHERE ar.alarm_id = %s AND ar.department_id = %s AND ar.is_attending = true
                ORDER BY ar.responded_at DESC NULLS LAST, u.first_name
            """, alarm[0], dept[0])
            
            # Combine datasets
            all_attendees = []
            
            for record in dept_attendance:
                # If they have attended_at, they're definitely on site (eta_future = False)
                if record[3]:  # attended_at is set
                    eta_future = False
                elif record[2]:  # Has ETA but no attended_at yet
                    # Compare in local timezone
                    if record[2].tzinfo is None:
                        # Naive datetime - assume it's in local timezone
                        eta_local = record[2].replace(tzinfo=LOCAL_TZ)
                    else:
                        # Convert to local timezone for comparison
                        eta_local = record[2].astimezone(LOCAL_TZ)
                    now_local = datetime.now(LOCAL_TZ)
                    eta_future = eta_local > now_local
                else:
                    eta_future = False
                all_attendees.append({
                    'first_name': record[0],
                    'last_name': record[1],
                    'eta': record[2].isoformat() if record[2] else None,
                    'attended_at': record[3].isoformat() if record[3] else None,
                    'comment': record[4],
                    'eta_future': eta_future,
                    'department_number': record[5],
                    'is_rd': record[6],
                    'is_chafoer': record[7]
                })
            
            for record in dept_responses:
                user_exists = False
                for existing in all_attendees:
                    if existing['first_name'] == record[0] and existing['last_name'] == record[1]:
                        user_exists = True
                        break
                
                if not user_exists:
                    # These people haven't arrived yet, so check if ETA is in the future
                    if record[2]:
                        # Compare in local timezone
                        if record[2].tzinfo is None:
                            # Naive datetime - assume it's in local timezone
                            eta_local = record[2].replace(tzinfo=LOCAL_TZ)
                        else:
                            # Convert to local timezone for comparison
                            eta_local = record[2].astimezone(LOCAL_TZ)
                        now_local = datetime.now(LOCAL_TZ)
                        eta_future = eta_local > now_local
                    else:
                        # No ETA means they're still coming (future)
                        eta_future = True
                    all_attendees.append({
                        'first_name': record[0],
                        'last_name': record[1],
                        'eta': record[2].isoformat() if record[2] else None,
                        'attended_at': None,
                        'comment': record[4],
                        'eta_future': eta_future,
                        'department_number': record[5],
                        'is_rd': record[6],
                        'is_chafoer': record[7]
                    })
            
            # Sort
            def sort_key(person):
                is_on_site = person['attended_at'] or (person['eta'] and not person['eta_future'])
                if is_on_site:
                    return (-1, 0)
                elif person['eta'] and person['eta_future']:
                    eta_str = person['eta']
                    if eta_str:
                        eta_dt = datetime.fromisoformat(eta_str.replace('Z', '+00:00'))
                        if eta_dt.tzinfo is None:
                            now = datetime.now()
                            time_remaining = (eta_dt - now).total_seconds()
                        else:
                            now = datetime.now(timezone.utc)
                            time_remaining = (eta_dt.astimezone(timezone.utc) - now).total_seconds()
                        return (0, time_remaining)
                return (9999999998, 0)
            
            all_attendees.sort(key=sort_key)
            attendance_by_alarm[alarm_id_str][dept_code_str] = all_attendees
    
    # Get role counts
    role_counts_by_alarm = {}
    for alarm in alarms:
        alarm_id_str = str(alarm[0])
        role_counts_by_alarm[alarm_id_str] = {}
        
        for dept in involved_departments:
            dept_code_str = dept[1]
            attendees = attendance_by_alarm.get(alarm_id_str, {}).get(dept_code_str, [])
            
            rd_count = sum(1 for person in attendees if person.get('is_rd'))
            chafoer_count = sum(1 for person in attendees if person.get('is_chafoer'))
            
            role_counts_by_alarm[alarm_id_str][dept_code_str] = {
                'rd_count': rd_count,
                'chafoer_count': chafoer_count
            }
    
    # Get comments
    comments_by_alarm = {}
    for alarm in alarms:
        alarm_id_str = str(alarm[0])
        comments_by_alarm[alarm_id_str] = {}
        
        for dept in involved_departments:
            dept_code_str = dept[1]
            
            dept_comments = db.sql_all("""
                SELECT u.first_name, u.last_name, ar.responded_at, ar.comment, ar.is_attending, u.is_rd, u.is_chafoer
                FROM alarm_responses ar
                JOIN users u ON ar.user_id = u.id
                WHERE ar.alarm_id = %s AND ar.department_id = %s 
                AND ar.comment IS NOT NULL AND ar.comment != ''
                ORDER BY ar.responded_at ASC
            """, alarm[0], dept[0])
            
            comments_list = []
            for record in dept_comments:
                comments_list.append({
                    'first_name': record[0],
                    'last_name': record[1],
                    'responded_at': record[2].isoformat() if record[2] else None,
                    'comment': record[3],
                    'is_attending': record[4],
                    'is_rd': record[5],
                    'is_chafoer': record[6]
                })
            
            comments_by_alarm[alarm_id_str][dept_code_str] = comments_list
    
    # Get other department counts
    other_dept_counts_by_alarm = {}
    if other_departments:
        for alarm in alarms:
            alarm_id_str = str(alarm[0])
            other_dept_counts_by_alarm[alarm_id_str] = {}
            
            for other_dept in other_departments:
                dept_code_str = other_dept[1]
                
                dept_attendance = db.sql_all("""
                    SELECT a.user_id, a.eta, a.attended_at, u.is_rd
                    FROM attendance a
                    JOIN users u ON a.user_id = u.id
                    WHERE a.alarm_id = %s AND a.department_id = %s
                """, alarm[0], other_dept[0])
                
                dept_responses = db.sql_all("""
                    SELECT ar.user_id, ar.eta, u.is_rd
                    FROM alarm_responses ar
                    JOIN users u ON ar.user_id = u.id
                    WHERE ar.alarm_id = %s AND ar.department_id = %s AND ar.is_attending = true
                """, alarm[0], other_dept[0])
                
                processed_user_ids = set()
                on_site_count = 0
                incoming_count = 0
                rd_count = 0
                
                for record in dept_attendance:
                    user_id = record[0]
                    if user_id not in processed_user_ids:
                        processed_user_ids.add(user_id)
                        eta = record[1]  # ETA
                        attended_at = record[2]  # attended_at
                        
                        print(f"DEBUG API other_dept {dept_code_str} attendance: user_id={user_id}, eta={eta}, attended_at={attended_at}", file=sys.stderr)
                        
                        # They're on site if:
                        # 1. They have attended_at set AND (no ETA OR ETA is in the past), OR
                        # 2. They have an ETA that is NOT in the future (even without attended_at)
                        is_on_site = False
                        if eta:
                            # Check if ETA is in the past
                            if eta.tzinfo is None:
                                eta_local = eta.replace(tzinfo=LOCAL_TZ)
                            else:
                                eta_local = eta.astimezone(LOCAL_TZ)
                            now_local = datetime.now(LOCAL_TZ)
                            is_on_site = eta_local <= now_local
                            print(f"DEBUG API: user_id={user_id} eta_local={eta_local}, now_local={now_local}, is_on_site={is_on_site}", file=sys.stderr)
                            # If ETA is in the future, they're NOT on site, even if attended_at is set
                            if not is_on_site:
                                print(f"DEBUG API: user_id={user_id} has future ETA - counting as incoming (ignoring attended_at)", file=sys.stderr)
                        elif attended_at:
                            # No ETA but has attended_at - definitely on site
                            is_on_site = True
                            print(f"DEBUG API: user_id={user_id} is on site because attended_at is set and no ETA", file=sys.stderr)
                        else:
                            print(f"DEBUG API: user_id={user_id} has no eta and no attended_at - counting as incoming", file=sys.stderr)
                        
                        if is_on_site:
                            on_site_count += 1
                            print(f"DEBUG API: user_id={user_id} counted as ON SITE (total on_site={on_site_count})", file=sys.stderr)
                        else:
                            incoming_count += 1
                            print(f"DEBUG API: user_id={user_id} counted as INCOMING (total incoming={incoming_count})", file=sys.stderr)
                        
                        if record[3]:
                            rd_count += 1
                
                for record in dept_responses:
                    user_id = record[0]
                    if user_id not in processed_user_ids:
                        eta = record[1]
                        print(f"DEBUG API other_dept {dept_code_str} response: user_id={user_id}, eta={eta}", file=sys.stderr)
                        if eta:
                            # Compare in local timezone
                            if eta.tzinfo is None:
                                # Naive datetime - assume it's in local timezone
                                eta_local = eta.replace(tzinfo=LOCAL_TZ)
                            else:
                                # Convert to local timezone for comparison
                                eta_local = eta.astimezone(LOCAL_TZ)
                            now_local = datetime.now(LOCAL_TZ)
                            eta_future = eta_local > now_local
                            print(f"DEBUG API: user_id={user_id} response eta_local={eta_local}, now_local={now_local}, eta_future={eta_future}", file=sys.stderr)
                        else:
                            eta_future = True
                            print(f"DEBUG API: user_id={user_id} response has no eta - counting as incoming", file=sys.stderr)
                        
                        if eta_future:
                            incoming_count += 1
                            print(f"DEBUG API: user_id={user_id} response counted as INCOMING (total incoming={incoming_count})", file=sys.stderr)
                        else:
                            on_site_count += 1
                            print(f"DEBUG API: user_id={user_id} response counted as ON SITE (total on_site={on_site_count})", file=sys.stderr)
                        if record[2]:
                            rd_count += 1
                        processed_user_ids.add(user_id)
                
                print(f"DEBUG API other_dept {dept_code_str} FINAL: on_site={on_site_count}, incoming={incoming_count}, rd={rd_count}", file=sys.stderr)
                other_dept_counts_by_alarm[alarm_id_str][dept_code_str] = {
                    'code': other_dept[1],
                    'name': other_dept[2],
                    'incoming': incoming_count,
                    'on_site': on_site_count,
                    'rd_count': rd_count
                }
    
    # Format alarms for JSON
    alarms_data = []
    for alarm in alarms:
        alarms_data.append({
            'id': str(alarm[0]),
            'description': alarm[1] or '',
            'occurred_at': alarm[2].isoformat() if alarm[2] else None,
            'kind': alarm[3],
            'alarm_type': alarm[4],
            'what': alarm[5],
            'where_location': alarm[6],
            'who_called': alarm[7]
        })
    
    return jsonify({
        'alarms': alarms_data,
        'attendance': attendance_by_alarm,
        'comments': comments_by_alarm,
        'role_counts': role_counts_by_alarm,
        'other_dept_counts': other_dept_counts_by_alarm,
        'involved_departments': [{'id': d[0], 'code': d[1], 'name': d[2]} for d in involved_departments]
    })

def init_app():
    """Initialize the application"""
    from dotenv import load_dotenv
    load_dotenv()
    
    # Initialize database
    db.init_db()
    
    return app

if __name__ == '__main__':
    # Allow running app.py directly
    app = init_app()
    port = int(os.getenv('TV_DISPLAY_PORT', '8001'))
    app.run(debug=True, host='0.0.0.0', port=port)

