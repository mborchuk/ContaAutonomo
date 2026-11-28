"""Customer routes: list, create, view, edit, delete.

Routes register on the core app under their own endpoint names
(`url_for('dashboard')`, …). They import from `contaautonomo.web`, never from
`contaautonomo.app`, and read `state.module_manager` when a request runs."""

from flask import (flash, redirect, render_template, request, url_for)

from contaautonomo.web import (app, db)
from contaautonomo.security.login import login_required
from contaautonomo.models import (Customer, Settings)
from contaautonomo.utils.currency_converter import get_currency_symbol
from contaautonomo.utils.timezones import clean_zone, local_now, zone_names


def _timezone_from_form():
    """The time zone typed in the form, or None; a name that is not a time
    zone is not saved and the owner is told."""
    typed = (request.form.get('timezone') or '').strip()
    name = clean_zone(typed)
    if typed and name is None:
        flash(f'"{typed[:64]}" is not a time zone, so none was saved. Choose one from the '
              'list, e.g. America/New_York.', 'warning')
    return name


@app.route('/customers')
@login_required
def customers():
    """Redirect to settings page where customers are now managed"""
    return redirect(url_for('settings') + '#customers')


@app.route('/customers/create', methods=['GET', 'POST'])
@login_required
def create_customer():
    if request.method == 'POST':
        customer = Customer(
            name=request.form['name'],
            vat_number=request.form.get('vat_number'),
            address=request.form.get('address'),
            city=request.form.get('city'),
            postal_code=request.form.get('postal_code'),
            country=request.form.get('country'),
            email=request.form.get('email'),
            phone=request.form.get('phone'),
            tax_type=request.form.get('tax_type', 'eu_b2b'),
            timezone=_timezone_from_form(),
        )
        db.session.add(customer)
        db.session.commit()
        flash('Customer created successfully!', 'success')
        return redirect(url_for('settings') + '#customers')

    return render_template('customer_form.html', customer=None, zone_names=zone_names())


@app.route('/customers/<int:id>')
@login_required
def view_customer(id):
    customer = db.get_or_404(Customer, id)

    # Get base currency from settings
    app_settings = Settings.query.first()
    base_currency = app_settings.base_currency if app_settings and app_settings.base_currency else 'EUR'
    base_currency_symbol = get_currency_symbol(base_currency)

    return render_template('customer_view.html', customer=customer,
                         base_currency=base_currency,
                         base_currency_symbol=base_currency_symbol,
                         local_time=local_now(customer.timezone) if customer.timezone else None)


@app.route('/customers/<int:id>/edit', methods=['GET', 'POST'])
@login_required
def edit_customer(id):
    customer = db.get_or_404(Customer, id)

    if request.method == 'POST':
        customer.name = request.form['name']
        customer.vat_number = request.form.get('vat_number')
        customer.address = request.form.get('address')
        customer.city = request.form.get('city')
        customer.postal_code = request.form.get('postal_code')
        customer.country = request.form.get('country')
        customer.email = request.form.get('email')
        customer.phone = request.form.get('phone')
        customer.tax_type = request.form.get('tax_type', 'eu_b2b')
        customer.timezone = _timezone_from_form()

        db.session.commit()
        flash('Customer updated successfully!', 'success')
        return redirect(url_for('view_customer', id=customer.id))

    return render_template('customer_form.html', customer=customer, zone_names=zone_names())


@app.route('/customers/<int:id>/delete', methods=['POST'])
@login_required
def delete_customer(id):
    customer = db.get_or_404(Customer, id)
    db.session.delete(customer)
    db.session.commit()
    flash('Customer deleted successfully!', 'success')
    return redirect(url_for('settings') + '#customers')
