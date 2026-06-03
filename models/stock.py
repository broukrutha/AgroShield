from datetime import datetime
from models.farmer import db

class Stock(db.Model):
    __tablename__  = 'stocks'
    id             = db.Column(db.Integer, primary_key=True)
    village        = db.Column(db.String(100), nullable=False)
    pesticide_name = db.Column(db.String(100), nullable=False)
    crop_type      = db.Column(db.String(50), default='Other', nullable=False) # Rice, Cotton, etc.
    season         = db.Column(db.String(20), default='kharif', nullable=False) # rabi, kharif
    total_bags     = db.Column(db.Integer, default=0)
    booked_bags    = db.Column(db.Integer, default=0)
    remaining_bags = db.Column(db.Integer, default=0)
    price_per_bag  = db.Column(db.Float, default=0.0)
    updated_at     = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    def to_dict(self):
        return {
            'id':             self.id,
            'village':        self.village,
            'pesticide_name': self.pesticide_name,
            'crop_type':      self.crop_type,
            'season':         self.season,
            'total':          self.total_bags,
            'booked':         self.booked_bags,
            'remaining':      self.remaining_bags,
            'price':          self.price_per_bag
        }