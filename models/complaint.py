from datetime import datetime
from models.farmer import db

class Complaint(db.Model):
    __tablename__ = 'complaints'
    id         = db.Column(db.Integer, primary_key=True)
    farmer_id  = db.Column(db.Integer, db.ForeignKey('farmers.id'), nullable=False)
    message    = db.Column(db.Text, nullable=True)
    audio_file = db.Column(db.String(200), nullable=True)
    status     = db.Column(db.String(20), default='open')  # open, resolved
    created_at = db.Column(db.DateTime, default=datetime.utcnow)