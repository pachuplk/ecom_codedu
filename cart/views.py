from django.shortcuts import get_object_or_404, render, redirect
from django.conf import settings
from django.http import Http404
import razorpay # type: ignore

from shop.models import Product
from .models import Cart, CartItem, Order


def _cart_id(request):
    cart = request.session.session_key
    if not cart:
        cart = request.session.create()
    return cart


def migrate_cart_session_to_user(request):
    if not request.user.is_authenticated:
        return
    session_cart_id = _cart_id(request)
    try:
        session_cart = Cart.objects.get(cart_id=session_cart_id)
    except Cart.DoesNotExist:
        return
    user_cart, _ = Cart.objects.get_or_create(user=request.user)
    for item in CartItem.objects.filter(cart=session_cart):
        item.cart = user_cart
        item.save()
    session_cart.delete()

def add_cart(request, product_id):
    product = get_object_or_404(Product, id=product_id)
    if request.user.is_authenticated:
        cart, _ = Cart.objects.get_or_create(user=request.user)
    else:
        cart, _ = Cart.objects.get_or_create(cart_id=_cart_id(request))

    cart_item, created = CartItem.objects.get_or_create(product=product, cart=cart)
    if created:
        cart_item.quantity = 1
    else:
        cart_item.quantity = (cart_item.quantity or 0) + 1
    cart_item.save()
    return redirect('cart:cart_detail')

def cart_remove(request, product_id):
    product = get_object_or_404(Product, id=product_id)
    if request.user.is_authenticated:
        cart = get_object_or_404(Cart, user=request.user)
    else:
        cart = get_object_or_404(Cart, cart_id=_cart_id(request))

    cart_item = get_object_or_404(CartItem, product=product, cart=cart)
    if cart_item.quantity > 1:
        cart_item.quantity -= 1
        cart_item.save()
    else:
        cart_item.delete()
    return redirect('cart:cart_detail')

def full_remove(request, product_id):
    product = get_object_or_404(Product, id=product_id)
    if request.user.is_authenticated:
        cart = get_object_or_404(Cart, user=request.user)
    else:
        cart = get_object_or_404(Cart, cart_id=_cart_id(request))

    cart_item = get_object_or_404(CartItem, product=product, cart=cart)
    cart_item.delete()
    return redirect('cart:cart_detail')

def cart_detail(request):
    # optional: migrate cart if user logged in now
    if request.user.is_authenticated:
        try:
            migrate_cart_session_to_user(request)
        except Exception:
            pass

    try:
        if request.user.is_authenticated:
            cart, _ = Cart.objects.get_or_create(user=request.user)
        else:
            cart, _ = Cart.objects.get_or_create(cart_id=_cart_id(request))
    except Cart.DoesNotExist:
        # empty cart
        cart = None

    cart_items = CartItem.objects.filter(cart=cart) if cart else []
    total = 0
    counter = 0
    for item in cart_items:
    
        price = getattr(item.product, 'get_final_price', None)
        if callable(price):
            unit_price = item.product.get_final_price()
        else:
            unit_price = getattr(item.product, 'price', 0)
        total += unit_price * item.quantity
        counter += item.quantity

    return render(request, 'cart.html', {
        'cart_items': cart_items,
        'total': total,
        'counter': counter,
    })


def checkout(request):
    # require login for checkout (you can remove this if you allow guest checkout)
    if not request.user.is_authenticated:
        return redirect('accounts:login')

    # ensure cart exists for this user
    cart, _ = Cart.objects.get_or_create(user=request.user)
    cart_items = CartItem.objects.filter(cart=cart)

    # compute total (use discounted price if method available)
    total = 0
    for item in cart_items:
        get_price = getattr(item.product, 'get_final_price', None)
        if callable(get_price):
            price = item.product.get_final_price()
        else:
            price = getattr(item.product, 'price', 0)
        total += price * item.quantity

    # amount in paise for razorpay
    amount_paise = int(total * 100)

    client = razorpay.Client(auth=(settings.RAZORPAY_KEY_ID, settings.RAZORPAY_KEY_SECRET))
    payment = client.order.create({
        'amount': amount_paise,
        'currency': 'INR',
        'payment_capture': '1'
    })

    # create our order record - be defensive with field names
    order_kwargs = {
        'user': request.user,
        'amount': total,
    }
    # try to attach razorpay_order_id field name used earlier
    try:
        order = Order.objects.create(razorpay_order_id=payment['id'], **order_kwargs)
    except TypeError:
        # fallback: maybe your model uses 'order_id' or 'razorpay_order' etc.
        # store in an available field as best-effort
        order = Order.objects.create(**order_kwargs)
        # attempt to set attribute if exists
        if hasattr(order, 'razorpay_order_id'):
            order.razorpay_order_id = payment['id']
            order.save()
        elif hasattr(order, 'order_id'):
            order.order_id = payment['id']
            order.save()

    context = {
        'cart_items': cart_items,
        'total': total,
        'payment': payment,
        'order': order,
        'razorpay_key_id': settings.RAZORPAY_KEY_ID,
    }
    return render(request, 'payment.html', context)


def payment_success(request):

    if request.method == "POST":
        data = request.POST
        order_id = data.get("razorpay_order_id") or data.get("order_id")
        payment_id = data.get("razorpay_payment_id") or data.get("payment_id")
        signature = data.get("razorpay_signature") or data.get("signature")
    else:
        order_id = request.GET.get("order_id") or request.GET.get("order")
        payment_id = request.GET.get("payment_id") or request.GET.get("payment")
        signature = request.GET.get("signature")

    if not order_id:
        
        return redirect('cart:cart_detail')


    order = None
    try:
        order = Order.objects.get(razorpay_order_id=order_id)
    except Exception:
        try:
            order = Order.objects.get(id=order_id)
        except Exception:
            try:
                order = Order.objects.get(order_id=order_id)
            except Exception:
                raise Http404("Order not found.")

    
    if hasattr(order, 'razorpay_payment_id'):
        order.razorpay_payment_id = payment_id
    elif hasattr(order, 'payment_id'):
        order.payment_id = payment_id

    if hasattr(order, 'razorpay_signature'):
        order.razorpay_signature = signature
    elif hasattr(order, 'signature'):
        order.signature = signature

    if hasattr(order, 'is_paid'):
        order.is_paid = True
    elif hasattr(order, 'paid'):
        order.paid = True

    order.save()


    try:
        Cart.objects.filter(user=order.user).delete()
    except Exception:
        
        try:
            Cart.objects.filter(cart_id=_cart_id(request)).delete()
        except Exception:
            pass

    return render(request, 'success.html', {'order': order})
