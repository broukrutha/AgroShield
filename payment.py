import stripe
import config

stripe.api_key = config.STRIPE_SECRET_KEY

def create_payment_intent(amount_inr):
    """
    Create a Stripe PaymentIntent.
    amount_inr: amount in Indian Rupees (converted to paise).
    Returns the PaymentIntent object.
    """
    try:
        intent = stripe.PaymentIntent.create(
            amount=int(amount_inr * 100), 
            currency='inr',
            payment_method_types=['card'],
        )
        return intent
    except Exception as e:
        print(f"Stripe error: {e}")
        return None

def verify_payment(payment_intent_id):
    """
    Verify a Stripe payment by checking its status.
    Returns True if payment succeeded.
    """
    try:
        intent = stripe.PaymentIntent.retrieve(payment_intent_id)
        return intent.status == 'succeeded'
    except Exception as e:
        print(f"Stripe verify error: {e}")
        return False