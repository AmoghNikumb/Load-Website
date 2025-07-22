from flask import Flask, render_template, redirect, url_for, flash, request
from flask_login import LoginManager, login_user, logout_user, login_required, current_user
from werkzeug.security import generate_password_hash

from config import Config
from models import db, User, Truck, LoadRecord

# Initialize Flask application
app = Flask(__name__)
app.config.from_object(Config)

# Initialize database
db.init_app(app)

# Initialize login manager
login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = 'login'

@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))

# Create database tables before first request
@app.before_first_request
def create_tables():
    db.create_all()
    # Create default admin user if none exists
    if User.query.filter_by(username='admin').first() is None:
        admin = User(
            username='admin',
            email='admin@example.com',
            is_owner=True,
            is_government=True
        )
        admin.set_password('admin')
        db.session.add(admin)
        db.session.commit()

# Routes
@app.route('/')
def home():
    return render_template('home.html')

@app.route('/about')
def about():
    return render_template('about.html')

@app.route('/login', methods=['GET', 'POST'])
def login():
    if current_user.is_authenticated:
        if current_user.is_owner:
            return redirect(url_for('owner_dashboard'))
        elif current_user.is_government:
            return redirect(url_for('government_dashboard'))
        
    if request.method == 'POST':
        username = request.form.get('username')
        password = request.form.get('password')
        
        user = User.query.filter_by(username=username).first()
        
        if user and user.check_password(password):
            login_user(user)
            flash('Login successful!', 'success')
            
            if user.is_owner:
                return redirect(url_for('owner_dashboard'))
            elif user.is_government:
                return redirect(url_for('government_dashboard'))
        else:
            flash('Invalid username or password', 'danger')
    
    return render_template('login.html')

@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        username = request.form.get('username')
        email = request.form.get('email')
        password = request.form.get('password')
        confirm_password = request.form.get('confirm_password')
        user_type = request.form.get('user_type')
        
        if password != confirm_password:
            flash('Passwords do not match', 'danger')
            return render_template('register.html')
        
        if User.query.filter_by(username=username).first():
            flash('Username already exists', 'danger')
            return render_template('register.html')
            
        if User.query.filter_by(email=email).first():
            flash('Email already registered', 'danger')
            return render_template('register.html')
        
        user = User(
            username=username,
            email=email,
            is_owner=(user_type == 'owner'),
            is_government=(user_type == 'government')
        )
        user.set_password(password)
        
        db.session.add(user)
        db.session.commit()
        
        flash('Registration successful! Please login.', 'success')
        return redirect(url_for('login'))
        
    return render_template('register.html')

@app.route('/logout')
@login_required
def logout():
    logout_user()
    flash('You have been logged out', 'info')
    return redirect(url_for('home'))

@app.route('/owner')
@login_required
def owner_dashboard():
    if not current_user.is_owner:
        flash('Access denied', 'danger')
        return redirect(url_for('home'))
    
    # Get trucks belonging to the current user
    trucks = Truck.query.filter_by(owner_id=current_user.id).all()
    return render_template('owner.html', trucks=trucks)

@app.route('/government')
@login_required
def government_dashboard():
    if not current_user.is_government:
        flash('Access denied', 'danger')
        return redirect(url_for('home'))
    
    # Get all load records for government monitoring
    records = LoadRecord.query.all()
    return render_template('government.html', records=records)

@app.route('/add_truck', methods=['GET', 'POST'])
@login_required
def add_truck():
    if not current_user.is_owner:
        flash('Access denied', 'danger')
        return redirect(url_for('home'))
    
    if request.method == 'POST':
        truck_number = request.form.get('truck_number')
        
        if Truck.query.filter_by(truck_number=truck_number).first():
            flash('Truck number already registered', 'danger')
            return redirect(url_for('add_truck'))
            
        truck = Truck(
            truck_number=truck_number,
            owner_id=current_user.id
        )
        
        db.session.add(truck)
        db.session.commit()
        
        flash('Truck added successfully', 'success')
        return redirect(url_for('owner_dashboard'))
        
    return render_template('add_truck.html')

@app.route('/add_load_record/<int:truck_id>', methods=['GET', 'POST'])
@login_required
def add_load_record(truck_id):
    if not current_user.is_owner:
        flash('Access denied', 'danger')
        return redirect(url_for('home'))
    
    truck = Truck.query.get_or_404(truck_id)
    
    # Check if the truck belongs to the current user
    if truck.owner_id != current_user.id:
        flash('Access denied', 'danger')
        return redirect(url_for('owner_dashboard'))
    
    if request.method == 'POST':
        weight = float(request.form.get('weight'))
        location = request.form.get('location')
        
        from datetime import datetime
        record = LoadRecord(
            truck_id=truck_id,
            weight=weight,
            location=location,
            timestamp=datetime.now()
        )
        
        db.session.add(record)
        db.session.commit()
        
        flash('Load record added successfully', 'success')
        return redirect(url_for('owner_dashboard'))
        
    return render_template('add_load_record.html', truck=truck)

if __name__ == '__main__':
    app.run(debug=True)