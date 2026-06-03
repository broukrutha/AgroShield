from datetime import datetime
from models.farmer import db

class Booking(db.Model):
    __tablename__ = 'bookings'
    id             = db.Column(db.Integer, primary_key=True)
    farmer_id      = db.Column(db.Integer, db.ForeignKey('farmers.id'), nullable=False)
    pesticide_name = db.Column(db.String(100), nullable=False)
    num_bags       = db.Column(db.Integer, nullable=False)
    season         = db.Column(db.String(20), default='kharif')
    booking_method = db.Column(db.String(20), default='online')  # online, phone, telegram
    payment_method = db.Column(db.String(20), default='cod')     # cod, online
    payment_status = db.Column(db.String(20), default='pending') # pending, paid
    razorpay_order_id   = db.Column(db.String(100), nullable=True)
    razorpay_payment_id = db.Column(db.String(100), nullable=True)
    status         = db.Column(db.String(20), default='pending') # pending, confirmed, cancelled
    admin_notes    = db.Column(db.Text, nullable=True)
    created_at     = db.Column(db.DateTime, default=datetime.utcnow)