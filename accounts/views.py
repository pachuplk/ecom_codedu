from django.shortcuts import render, redirect
from django.contrib import messages
from .forms import RegistrationForm
from cart.models import Order
from django.contrib.auth import logout

def register(request):
    if request.method == 'POST':
        form = RegistrationForm(request.POST)
        if form.is_valid():
            user = form.save()
            username = form.cleaned_data.get('username')
            messages.success(request, f"🎉 Registration successful, {username}! You can now login.")
            return redirect('accounts:login')
        else:
            messages.error(request, "Please correct the errors below 👇")
    else:
        form = RegistrationForm()

    return render(request, 'register.html', {'form': form})

def profile(request):
    user = request.user
    orders = Order.objects.filter(user=user)
    return render(request, 'profile.html', {'user': user, 'order': orders})

def logout_view(request):
    logout(request)
    return redirect('shop:allProdCat')
