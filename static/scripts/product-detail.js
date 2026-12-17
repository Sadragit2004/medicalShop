/* =====================================================
   صفحه جزئیات محصول (product_detail.html)
   اسکریپت‌های اختصاصی صفحه محصول
   ===================================================== */

// ========================
// ابزارهای کمکی
// ========================
function getCsrfToken() {
    const csrfInput = document.querySelector('[name=csrfmiddlewaretoken]');
    return csrfInput ? csrfInput.value : '';
}

// ========================
// مدیریت تعداد سفارش و قیمت کل
// ========================
/* =====================================================
   مدیریت تعداد سفارش
   - پله خرید (step) از data-step خوانده می‌شود (مثلاً ۶ تا ۶ تا)
   - حداقل سفارش: برای فروش کارتنی حداقل تعداد کارتن (data-min)،
     برای فروش محدود یک پله و برای فروش تک‌واحدی یک عدد
   - سقف سفارش از موجودی واقعی محصول محاسبه می‌شود و برای فروش پله‌ای
     به بزرگ‌ترین مضرب مجاز پله محدود می‌شود
   - دکمه‌های انتخاب سریع: حداقل، حداقل + یک پله، حداقل + دو پله
   - + و − همیشه روی مضرب بعدی/قبلی پله می‌روند
   - نگه‌داشتن + یا − تعداد را پشت‌سرهم تغییر می‌دهد
   - تایپ آزاد با پشتیبانی از ارقام فارسی/عربی/لاتین؛ هنگام خروج از فیلد
     مقدار به نزدیک‌ترین مضرب مجاز گرد می‌شود
   ===================================================== */
function initOrderStepper() {
    const root = document.getElementById('pd-order-stepper');
    if (!root) return;

    const input = document.getElementById('quantity');
    const countLabel = document.getElementById('pd-order-count');
    const unitLabel = document.getElementById('pd-order-unit');
    const decreaseButton = document.getElementById('pd-order-decrease');
    const increaseButton = document.getElementById('pd-order-increase');
    const quickBox = document.getElementById('pd-order-quick');
    const limitMessage = document.getElementById('pd-order-limit-message');
    const unitsLabel = document.getElementById('pd-order-units');
    const packBox = document.getElementById('pd-order-pack');
    const packText = document.getElementById('pd-order-pack-text');
    const hintLabel = document.getElementById('pd-order-hint');
    const maxLabel = document.getElementById('pd-order-max');
    const addButton = document.querySelector('#arv-btn .add-to-cart-desktop') || document.querySelector('.add-to-cart-desktop');
    const addButtonText = addButton ? addButton.querySelector('.add-to-cart-text') : null;

    if (!input || !countLabel || !decreaseButton || !increaseButton) return;

    const fa = n => Number(n).toLocaleString('fa-IR');

    let saleType = Number.parseInt(root.dataset.saleType, 10) || 1;
    let step = Math.max(1, Number.parseInt(root.dataset.step, 10) || 1);
    let minInput = Math.max(1, Number.parseInt(root.dataset.min, 10) || 1);
    let perCarton = Math.max(1, Number.parseInt(root.dataset.perCarton, 10) || 1);
    let rawMax = Math.max(0, Number.parseInt(root.dataset.max, 10) || 0);
    let packName = (root.dataset.packLabel || '').trim() || 'بسته';
    let unitName = (root.dataset.unitLabel || '').trim() || (saleType === 2 ? packName : 'عدد');

    let maxAllowed = 0;
    let minQuantity = 0;
    let minimumBase = 1;
    let quantity = 0;
    let isBusy = false;
    let messageTimer = null;
    let quickButtons = [];

    function normalizeDigits(value) {
        return String(value)
            .replace(/[۰-۹]/g, digit => String('۰۱۲۳۴۵۶۷۸۹'.indexOf(digit)))
            .replace(/[٠-٩]/g, digit => String('٠١٢٣٤٥٦٧٨٩'.indexOf(digit)))
            .replace(/[^0-9]/g, '');
    }

    function getPricedQuantity(value) {
        return saleType === 2 ? value * perCarton : value;
    }

    function applyLimits() {
        minimumBase = saleType === 2 ? Math.max(1, minInput) : step;
        const steppedMax = rawMax > 0 ? Math.floor(rawMax / step) * step : 0;

        if (rawMax >= minimumBase && steppedMax >= minimumBase) {
            maxAllowed = steppedMax;
            minQuantity = minimumBase;
        } else {
            maxAllowed = 0;
            minQuantity = 0;
        }
    }

    function emptyLimitMessage() {
        if (rawMax > 0 && minimumBase > 1) {
            return 'موجودی برای حداقل سفارش ' + fa(minimumBase) + ' ' + unitName + ' کافی نیست.';
        }
        return 'در حال حاضر موجودی قابل سفارش برای این محصول وجود ندارد.';
    }

    function maxOrderMessage() {
        return 'حداکثر تعداد قابل سفارش ' + fa(maxAllowed) + ' ' + unitName + ' است.';
    }

    function setNotice(message, options = {}) {
        if (!limitMessage) return;
        clearTimeout(messageTimer);
        messageTimer = null;

        if (!message) {
            limitMessage.textContent = '';
            limitMessage.hidden = true;
            limitMessage.classList.remove('is-error');
            return;
        }

        limitMessage.textContent = message;
        limitMessage.hidden = false;
        limitMessage.classList.toggle('is-error', options.tone === 'error');

        if (options.autoHideMs) {
            messageTimer = setTimeout(() => {
                limitMessage.hidden = true;
                limitMessage.textContent = '';
                limitMessage.classList.remove('is-error');
            }, options.autoHideMs);
        }
    }

    function isValidQuantity(value) {
        return maxAllowed > 0 &&
            value >= minQuantity &&
            value <= maxAllowed &&
            value % step === 0;
    }

    function updateSummary(writeInput = true) {
        if (writeInput) input.value = String(quantity);

        countLabel.textContent = fa(quantity);
        if (unitLabel) unitLabel.textContent = unitName;

        const valid = isValidQuantity(quantity);
        const nextUp = (Math.floor(quantity / step) + 1) * step;

        decreaseButton.disabled = isBusy || maxAllowed <= 0 || quantity <= minQuantity;
        increaseButton.disabled = isBusy || maxAllowed <= 0 || nextUp > maxAllowed;

        quickButtons.forEach(button => {
            const quickValue = Number.parseInt(button.dataset.quickQuantity, 10);
            const active = valid && quantity === quickValue;
            button.disabled = isBusy;
            button.classList.toggle('is-active', active);
            button.setAttribute('aria-pressed', active ? 'true' : 'false');
        });

        if (unitsLabel) {
            const showUnits = saleType === 2 && perCarton > 1 && quantity > 1;
            if (showUnits) {
                unitsLabel.textContent = 'معادل ' + fa(quantity * perCarton) + ' عدد محصول';
            }
            unitsLabel.hidden = !showUnits;
        }

        if (packBox && packText) {
            const showPack = saleType === 2;
            if (showPack) {
                packText.textContent = 'هر ' + packName + ' شامل ' + fa(perCarton) + ' عدد محصول است.';
            }
            packBox.hidden = !showPack;
        }

        if (hintLabel) {
            const showHint = saleType === 3;
            if (showHint) {
                hintLabel.textContent = 'سفارش فقط در مضرب‌های ' + fa(step) + ' ' + unitName + ' امکان‌پذیر است.';
            } else {
                hintLabel.textContent = '';
            }
            hintLabel.hidden = !showHint;
        }

        if (maxLabel) {
            maxLabel.textContent = maxAllowed > 0
                ? 'حداکثر ' + fa(maxAllowed) + ' ' + unitName
                : 'ناموجود';
        }

        if (addButton) {
            addButton.dataset.quantity = String(quantity);
            addButton.disabled = isBusy || !valid;
            addButton.setAttribute('aria-disabled', addButton.disabled ? 'true' : 'false');
        }

        if (addButtonText && !isBusy) {
            if (maxAllowed <= 0) {
                addButtonText.textContent = 'ناموجود';
            } else if (valid) {
                addButtonText.textContent = 'افزودن ' + fa(quantity) + ' ' + unitName + ' به سبد خرید';
            } else {
                addButtonText.textContent = 'افزودن به سبد خرید';
            }
        }

        updateTotalPrice(getPricedQuantity(quantity));
    }

    function snapQuantity(value) {
        if (maxAllowed <= 0) return 0;

        let parsed = Number.parseInt(value, 10);
        if (!Number.isFinite(parsed) || parsed <= 0) return minQuantity;

        parsed = Math.min(parsed, maxAllowed);
        let snapped = Math.round(parsed / step) * step;
        if (snapped < minQuantity) snapped = minQuantity;
        if (snapped > maxAllowed) snapped = maxAllowed;
        return snapped;
    }

    function setQuantity(value, options = {}) {
        let parsed = Number.parseInt(value, 10);
        if (!Number.isFinite(parsed) || parsed < 0) parsed = 0;

        if (maxAllowed <= 0) {
            parsed = 0;
        } else {
            parsed = Math.min(parsed, maxAllowed);
        }

        quantity = options.snap === false ? parsed : snapQuantity(parsed);
        if (options.clearMessage !== false) setNotice('');
        updateSummary(options.writeInput !== false);
    }

    function renderQuickButtons() {
        if (!quickBox) return;
        quickBox.innerHTML = '';
        quickButtons = [];

        const showQuick = (saleType === 2 || step > 1) && maxAllowed > 0;
        if (!showQuick) {
            quickBox.hidden = true;
            return;
        }

        const values = [0, 1, 2]
            .map(offset => minQuantity + offset * step)
            .filter((value, index, list) => value <= maxAllowed && list.indexOf(value) === index);

        if (values.length < 2) {
            quickBox.hidden = true;
            return;
        }

        values.forEach(value => {
            const button = document.createElement('button');
            button.type = 'button';
            button.className = 'pd-order-quick-btn';
            button.dataset.quickQuantity = String(value);
            button.textContent = fa(value);
            button.setAttribute('aria-label', 'انتخاب ' + fa(value) + ' ' + unitName);
            button.setAttribute('aria-pressed', 'false');
            button.addEventListener('click', () => setQuantity(value, { snap: false }));
            quickBox.appendChild(button);
            quickButtons.push(button);
        });

        quickBox.hidden = false;
    }

    function changeQuantity(direction) {
        if (isBusy) return false;

        if (maxAllowed <= 0) {
            setNotice(emptyLimitMessage(), { tone: 'error' });
            return false;
        }

        let next;
        if (direction > 0) {
            next = (Math.floor(quantity / step) + 1) * step;
            if (next > maxAllowed) {
                setNotice(maxOrderMessage(), { autoHideMs: 2500 });
                return false;
            }
        } else {
            if (quantity <= minQuantity) return false;
            next = (Math.ceil(quantity / step) - 1) * step;
            if (next < minQuantity) next = minQuantity;
            if (next >= quantity) next = Math.max(minQuantity, quantity - step);
        }

        setQuantity(Math.max(0, next), { snap: false });
        return true;
    }

    function bindHold(button, direction) {
        let delayTimer = null;
        let repeatTimer = null;

        const stop = () => {
            clearTimeout(delayTimer);
            clearInterval(repeatTimer);
            delayTimer = repeatTimer = null;
        };

        button.addEventListener('pointerdown', event => {
            if (button.disabled || isBusy) return;
            if (event.pointerType === 'mouse' && event.button !== 0) return;
            event.preventDefault();

            changeQuantity(direction);

            delayTimer = setTimeout(() => {
                repeatTimer = setInterval(() => {
                    if (button.disabled || isBusy || !changeQuantity(direction)) stop();
                }, 110);
            }, 420);
        });

        ['pointerup', 'pointerleave', 'pointercancel'].forEach(name => {
            button.addEventListener(name, stop);
        });
        button.addEventListener('contextmenu', event => event.preventDefault());

        button.addEventListener('click', event => {
            if (event.detail === 0) changeQuantity(direction);
        });
    }

    bindHold(decreaseButton, -1);
    bindHold(increaseButton, 1);

    input.addEventListener('focus', () => {
        setTimeout(() => input.select(), 0);
    });

    input.addEventListener('input', () => {
        if (isBusy) return;

        if (maxAllowed <= 0) {
            input.value = '';
            quantity = 0;
            setNotice(emptyLimitMessage(), { tone: 'error' });
            updateSummary(false);
            return;
        }

        let cleanValue = normalizeDigits(input.value).replace(/^0+(?=\d)/, '');
        let parsed = cleanValue === '' ? 0 : Number.parseInt(cleanValue, 10);
        if (!Number.isFinite(parsed)) parsed = 0;

        if (parsed > maxAllowed) {
            parsed = maxAllowed;
            cleanValue = String(maxAllowed);
            setNotice(maxOrderMessage(), { autoHideMs: 2500 });
        } else {
            setNotice('');
        }

        if (input.value !== cleanValue) input.value = cleanValue;
        quantity = parsed;
        updateSummary(false);
    });

    input.addEventListener('blur', () => {
        if (isBusy) return;

        const typed = Number.parseInt(normalizeDigits(input.value), 10) || 0;
        const snapped = snapQuantity(typed);
        setQuantity(snapped, { snap: false, clearMessage: true });

        if (typed > 0 && snapped !== typed && step > 1) {
            setNotice(
                'تعداد به نزدیک‌ترین مضرب ' + fa(step) + ' یعنی ' + fa(snapped) + ' ' + unitName + ' تنظیم شد.',
                { autoHideMs: 3000 }
            );
        }
    });

    input.addEventListener('keydown', event => {
        if (event.key === 'ArrowUp') {
            event.preventDefault();
            changeQuantity(1);
        } else if (event.key === 'ArrowDown') {
            event.preventDefault();
            changeQuantity(-1);
        } else if (event.key === 'Enter') {
            event.preventDefault();
            input.blur();
        }
    });

    function setBusy(busy) {
        isBusy = Boolean(busy);
        root.classList.toggle('is-busy', isBusy);
        input.readOnly = isBusy;
        if (isBusy) {
            input.setAttribute('aria-readonly', 'true');
        } else {
            input.removeAttribute('aria-readonly');
        }
        if (addButton) addButton.setAttribute('aria-busy', isBusy ? 'true' : 'false');
        updateSummary(false);
    }

    function configure(options = {}) {
        if (isBusy || !options || typeof options !== 'object') return;

        const nextSaleType = Number.parseInt(options.saleType, 10);
        if (Number.isFinite(nextSaleType) && nextSaleType > 0) saleType = nextSaleType;

        const nextStep = Number.parseInt(options.step, 10);
        step = Math.max(1, Number.isFinite(nextStep) ? nextStep : 1);

        const nextMin = Number.parseInt(options.min, 10);
        minInput = Math.max(1, Number.isFinite(nextMin) ? nextMin : 1);

        const nextPerCarton = Number.parseInt(options.perCarton, 10);
        perCarton = Math.max(1, Number.isFinite(nextPerCarton) ? nextPerCarton : 1);

        if (typeof options.packLabel === 'string' && options.packLabel.trim()) {
            packName = options.packLabel.trim();
        }

        unitName = typeof options.unitLabel === 'string' && options.unitLabel.trim()
            ? options.unitLabel.trim()
            : (saleType === 2 ? packName : 'عدد');

        const nextMax = Number.parseInt(options.max, 10);
        rawMax = Math.max(0, Number.isFinite(nextMax) ? nextMax : 0);

        root.dataset.saleType = String(saleType);
        root.dataset.step = String(step);
        root.dataset.min = String(minInput);
        root.dataset.perCarton = String(perCarton);
        root.dataset.max = String(rawMax);
        root.dataset.unitLabel = unitName;
        root.dataset.packLabel = packName;

        applyLimits();
        setNotice('');
        renderQuickButtons();
        setQuantity(maxAllowed > 0 ? minQuantity : 0, { snap: false });
        if (maxAllowed <= 0) {
            setNotice(emptyLimitMessage(), { tone: 'error' });
        }
    }

    applyLimits();
    renderQuickButtons();
    setQuantity(maxAllowed > 0 ? minQuantity : 0, { snap: false });
    if (maxAllowed <= 0) {
        setNotice(emptyLimitMessage(), { tone: 'error' });
    }

    window.pdOrderStepper = {
        getQuantity: () => quantity,
        getSaleType: () => saleType,
        getUnitLabel: () => unitName,
        getPackLabel: () => packName,
        isBusy: () => isBusy,
        setBusy,
        configure,
        setQuantity: (value, options = {}) => setQuantity(value, options),
        refresh: () => updateSummary(true)
    };
}

function updateTotalPrice(quantity) {
    const safeQuantity = Math.max(0, Number(quantity) || 0);
    const totalElement = document.getElementById('total-price');
    const originalTotalElement = document.getElementById('original-total-price');

    if (totalElement) {
        const unitPrice = Number(totalElement.dataset.unitPrice || 0) || 0;
        totalElement.textContent = (unitPrice * safeQuantity).toLocaleString('en-US') + ' تومان';
    }

    if (originalTotalElement) {
        const originalUnitPrice = Number(originalTotalElement.dataset.unitPrice || 0) || 0;
        originalTotalElement.textContent = (originalUnitPrice * safeQuantity).toLocaleString('en-US') + ' تومان';
    }
}

// تابع نمایش toast
function showToast(message, type = 'info') {
    const toast = document.createElement('div');
    toast.className = `fixed top-5 right-5 z-50 px-4 py-3 rounded-lg shadow-lg transition-all duration-300 transform translate-x-full ${
        type === 'success' ? 'bg-green-500 text-white' :
        type === 'error' ? 'bg-red-500 text-white' :
        'bg-blue-500 text-white'
    }`;

    toast.innerHTML = `
        <div class="flex items-center gap-2">
            <svg class="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                ${type === 'success' ? '<path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M5 13l4 4L19 7"></path>' :
                  type === 'error' ? '<path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M6 18L18 6M6 6l12 12"></path>' :
                  '<path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M13 16h-1v-4h-1m1-4h.01M21 12a9 9 0 11-18 0 9 9 0 0118 0z"></path>'}
            </svg>
            <span>${message}</span>
        </div>
    `;

    document.body.appendChild(toast);

    setTimeout(() => {
        toast.classList.remove('translate-x-full');
        toast.classList.add('translate-x-0');
    }, 10);

    setTimeout(() => {
        toast.classList.remove('translate-x-0');
        toast.classList.add('translate-x-full');
        setTimeout(() => {
            if (toast.parentNode) {
                toast.parentNode.removeChild(toast);
            }
        }, 300);
    }, 3000);
}

// ========================
// انتخاب سایز محصول
// ========================
document.addEventListener('DOMContentLoaded', function() {
    const sizeOptions = document.querySelectorAll('.size-option');
    const selectedSizeInput = document.getElementById('selected-size');
    let selectedSizeId = null;

    sizeOptions.forEach((option, index) => {
        if (index === 0) {
            option.querySelector('div').classList.add(
                'border-green-500',
                'bg-green-50',
                'text-green-600',
                'dark:bg-green-900/20',
                'dark:text-green-300',
                'dark:border-green-400'
            );
            selectedSizeId = option.dataset.sizeId;
            selectedSizeInput.value = selectedSizeId;
        }

        option.addEventListener('click', function() {
            const sizeId = this.dataset.sizeId;
            const sizeValue = this.dataset.sizeValue;

            sizeOptions.forEach(opt => {
                opt.querySelector('div').classList.remove(
                    'border-green-500',
                    'bg-green-50',
                    'text-green-600',
                    'peer-checked:ring-1',
                    'peer-checked:ring-green-300',
                    'dark:bg-green-900/20',
                    'dark:text-green-300',
                    'dark:border-green-400',
                    'dark:peer-checked:ring-green-800'
                );
                opt.querySelector('div').classList.add(
                    'border-gray-200',
                    'dark:border-gray-700',
                    'bg-white',
                    'dark:bg-gray-800',
                    'text-slate-700',
                    'dark:text-slate-300'
                );
            });

            this.querySelector('div').classList.add(
                'border-green-500',
                'bg-green-50',
                'text-green-600',
                'dark:bg-green-900/20',
                'dark:text-green-300',
                'dark:border-green-400'
            );
            this.querySelector('div').classList.remove(
                'border-gray-200',
                'dark:border-gray-700',
                'bg-white',
                'dark:bg-gray-800',
                'text-slate-700',
                'dark:text-slate-300'
            );

            selectedSizeId = sizeId;
            selectedSizeInput.value = selectedSizeId;
        });
    });
});

// ========================
// تعاملات صفحه محصول (گالری، جدول‌ها، تب‌ها، دیدگاه‌ها و خرید)
// ========================
document.addEventListener('DOMContentLoaded', function() {
    initOrderStepper();

    // ========================
    // گالری ترکیبی (ویدیو + عکس) و لایت‌باکس
    // ========================
    try {
        const pdGallery = document.getElementById('pd-gallery');
        if (pdGallery) {
            const slides = Array.from(pdGallery.querySelectorAll('.pd-slide'));
            const thumbs = Array.from(pdGallery.querySelectorAll('.pd-thumb'));
            const prevBtn = pdGallery.querySelector('.pd-arrow-prev');
            const nextBtn = pdGallery.querySelector('.pd-arrow-next');
            const counter = pdGallery.querySelector('.pd-counter');
            const stage = pdGallery.querySelector('.pd-stage');
            let current = Math.max(0, slides.findIndex(s => s.classList.contains('is-active')));

            function showSlide(index, fromUser) {
                if (!slides.length) return;
                if (index < 0) index = slides.length - 1;
                if (index >= slides.length) index = 0;

                slides.forEach((slide, k) => {
                    const isOn = k === index;
                    slide.classList.toggle('is-active', isOn);

                    const frame = slide.querySelector('iframe');
                    if (frame) {
                        if (isOn) {
                            if (!frame.getAttribute('src')) {
                                frame.setAttribute('src', frame.dataset.src);
                            }
                        } else {
                            // توقف ویدیو هنگام رفتن به عکس‌ها
                            frame.removeAttribute('src');
                        }
                    }
                });

                thumbs.forEach((thumb, k) => thumb.classList.toggle('is-active', k === index));

                if (fromUser && thumbs[index]) {
                    const box = thumbs[index].parentElement;
                    const target = thumbs[index].offsetLeft - (box.clientWidth / 2) + (thumbs[index].clientWidth / 2);
                    box.scrollTo({ left: target, behavior: 'smooth' });
                }

                current = index;
                if (counter) counter.textContent = (index + 1).toLocaleString('fa-IR') + ' / ' + slides.length.toLocaleString('fa-IR');
            }

            // مقداردهی اولیه (بارگذاری ویدیو اگر اسلاید اول ویدیوست)
            showSlide(current, false);

            if (slides.length < 2) {
                if (prevBtn) prevBtn.style.display = 'none';
                if (nextBtn) nextBtn.style.display = 'none';
                if (counter) counter.style.display = 'none';
            }

            thumbs.forEach((thumb, k) => thumb.addEventListener('click', () => showSlide(k, true)));
            if (prevBtn) prevBtn.addEventListener('click', () => showSlide(current - 1, true));
            if (nextBtn) nextBtn.addEventListener('click', () => showSlide(current + 1, true));

            // سوایپ در موبایل (راست‌به‌چپ)
            let touchStartX = 0;
            stage.addEventListener('touchstart', (e) => {
                touchStartX = e.changedTouches[0].clientX;
            }, { passive: true });
            stage.addEventListener('touchend', (e) => {
                const diff = e.changedTouches[0].clientX - touchStartX;
                if (Math.abs(diff) > 50) {
                    if (diff < 0) showSlide(current - 1, true);
                    else showSlide(current + 1, true);
                }
            }, { passive: true });

            // لایت‌باکس (فقط برای عکس‌ها)
            const lightbox = document.getElementById('pd-lightbox');
            const lightboxImg = lightbox.querySelector('img');
            const imageSlides = slides.filter(s => s.querySelector('img'));
            const imageSources = imageSlides.map(s => s.querySelector('img').getAttribute('src'));
            let lightIndex = 0;

            function openLightbox(i) {
                lightIndex = (i + imageSources.length) % imageSources.length;
                lightboxImg.src = imageSources[lightIndex];
                lightbox.classList.add('is-open');
                lightbox.setAttribute('aria-hidden', 'false');
                document.body.style.overflow = 'hidden';
            }

            function closeLightbox() {
                lightbox.classList.remove('is-open');
                lightbox.setAttribute('aria-hidden', 'true');
                document.body.style.overflow = '';
            }

            imageSlides.forEach((slide, i) => {
                slide.querySelector('img').addEventListener('click', () => openLightbox(i));
            });

            lightbox.querySelector('.pd-lightbox-close').addEventListener('click', closeLightbox);
            lightbox.querySelector('.pd-lightbox-prev').addEventListener('click', (e) => {
                e.stopPropagation();
                openLightbox(lightIndex - 1);
            });
            lightbox.querySelector('.pd-lightbox-next').addEventListener('click', (e) => {
                e.stopPropagation();
                openLightbox(lightIndex + 1);
            });
            lightbox.addEventListener('click', (e) => {
                if (e.target === lightbox) closeLightbox();
            });
            document.addEventListener('keydown', (e) => {
                if (!lightbox.classList.contains('is-open')) return;
                if (e.key === 'Escape') closeLightbox();
                if (e.key === 'ArrowLeft') openLightbox(lightIndex + 1);
                if (e.key === 'ArrowRight') openLightbox(lightIndex - 1);
            });
        }
    } catch (galleryError) {
        console.error('Gallery error:', galleryError);
    }

    // ========================
    // جدول‌های معرفی محصول:
    // دور هر جدول یک قاب اسکرول افقی می‌سازیم (مناسب موبایل)
    // ========================
    let pdCheckTables = function() {};
    try {
        const descBox = document.querySelector('.product-description-content');
        if (descBox) {
            const tableItems = [];

            descBox.querySelectorAll('table').forEach(function(table) {
                if (table.closest('.pd-table-wrap')) return;

                // حذف عرض/ارتفاع ثابتی که ادیتور روی خود جدول گذاشته
                table.removeAttribute('width');
                table.removeAttribute('height');
                table.removeAttribute('border');

                const wrap = document.createElement('div');
                wrap.className = 'pd-table-wrap';
                table.parentNode.insertBefore(wrap, table);
                wrap.appendChild(table);

                // جدول با 3 ستون یا بیشتر روی موبایل فشرده نشود
                let maxCols = 0;
                table.querySelectorAll('tr').forEach(function(tr) {
                    maxCols = Math.max(maxCols, tr.children.length);
                });
                if (maxCols > 2) wrap.classList.add('is-wide');

                // راهنمای اسکرول (فقط وقتی لازم است نشان داده می‌شود)
                const hint = document.createElement('div');
                hint.className = 'pd-table-hint';
                hint.hidden = true;
                hint.textContent = '↔ برای دیدن همه ستون‌ها، جدول را به چپ و راست بکشید';
                wrap.parentNode.insertBefore(hint, wrap);

                wrap.addEventListener('scroll', function() {
                    if (Math.abs(wrap.scrollLeft) > 8) hint.hidden = true;
                }, { passive: true });

                tableItems.push({ wrap: wrap, hint: hint });
            });

            pdCheckTables = function() {
                tableItems.forEach(function(item) {
                    const overflowing = item.wrap.scrollWidth > item.wrap.clientWidth + 2;
                    const atStart = Math.abs(item.wrap.scrollLeft) <= 8;
                    item.hint.hidden = !(overflowing && atStart);
                });
            };

            pdCheckTables();
            window.addEventListener('resize', pdCheckTables);
            window.addEventListener('load', pdCheckTables);
        }
    } catch (tableError) {
        console.error('Table wrap error:', tableError);
    }

    // ========================
    // Tab management
    // ========================
    const tabBtns = document.querySelectorAll('.tab-btn');
    const tabContents = document.querySelectorAll('.tab-content');

    tabBtns.forEach(btn => {
        btn.addEventListener('click', () => {
            const target = btn.getAttribute('data-target');

            tabBtns.forEach(b => b.classList.remove('text-blue-500'));
            tabBtns.forEach(b => b.classList.add('text-gray-500', 'dark:text-gray-300'));

            btn.classList.remove('text-gray-500', 'dark:text-gray-300');
            btn.classList.add('text-blue-500');

            tabContents.forEach(content => content.classList.add('hidden'));
            document.querySelector(`.${target}`).classList.remove('hidden');

            // بعد از برگشت به تب معرفی، راهنمای اسکرول جدول‌ها دوباره بررسی شود
            pdCheckTables();
        });
    });

    // ========================
    // More comments button
    // ========================
    const moreCommentBtn = document.querySelector('.more-comment-btn');
    if (moreCommentBtn) {
        moreCommentBtn.addEventListener('click', function() {
            const hiddenComments = document.querySelectorAll('.hidden-comment-item');
            hiddenComments.forEach(comment => {
                comment.classList.remove('hidden');
            });
            this.remove();
        });
    }

    // ========================
    // Comment submission
    // ========================
    const submitCommentBtn = document.querySelector('.submit-comment-btn');
    if (submitCommentBtn) {
        submitCommentBtn.addEventListener('click', function() {
            const productSlug = this.getAttribute('data-product-slug');
            const text = document.getElementById('comment-text').value.trim();
            const typeBtn = document.querySelector('.comment-type-btn.text-green-600, .comment-type-btn.text-red-500');
            const type = typeBtn ? typeBtn.getAttribute('data-type') : 'recommend';

            if (!text) {
                alert('لطفا متن دیدگاه را وارد کنید');
                return;
            }

            if (text.length < 10) {
                alert('متن دیدگاه باید حداقل ۱۰ کاراکتر باشد');
                return;
            }

            const originalText = this.textContent;
            this.textContent = 'در حال ارسال...';
            this.disabled = true;

            const formData = new FormData();
            formData.append('text', text);
            formData.append('type', type);
            formData.append('csrfmiddlewaretoken', getCsrfToken());

            fetch(`/product/${productSlug}/comment/add/`, {
                method: 'POST',
                body: formData
            })
            .then(response => response.json())
            .then(data => {
                this.textContent = originalText;
                this.disabled = false;

                if (data.success) {
                    alert('دیدگاه با موفقیت ثبت شد');
                    location.reload();
                } else {
                    alert('خطا: ' + data.error);
                }
            })
            .catch(error => {
                this.textContent = originalText;
                this.disabled = false;
                console.error('Error:', error);
                alert('خطا در ارتباط با سرور');
            });
        });
    }

    // ========================
    // Comment type selection
    // ========================
    const commentTypeBtns = document.querySelectorAll('.comment-type-btn');
    commentTypeBtns.forEach(btn => {
        btn.addEventListener('click', function() {
            commentTypeBtns.forEach(b => {
                b.classList.remove('text-green-600', 'text-red-500',
                                  'ring-green-600', 'ring-[#EF4343]',
                                  'dark:focus:ring-green-600', 'dark:focus:ring-[#EF4343]');
                b.classList.add('ring-transparent', 'dark:ring-white/20');
            });

            this.classList.remove('ring-transparent', 'dark:ring-white/20');
            if (this.getAttribute('data-type') === 'recommend') {
                this.classList.add('text-green-600', 'ring-green-600', 'dark:focus:ring-green-600');
            } else {
                this.classList.add('text-red-500', 'ring-[#EF4343]', 'dark:focus:ring-[#EF4343]');
            }
        });
    });

});

// ========================
// علاقه‌مندی‌ها (افزودن / حذف / بررسی وضعیت)
// ========================
document.addEventListener('DOMContentLoaded', function() {
    const csrfToken = getCsrfToken();

    function updateFavoriteIcon(productId, isFavorite) {
        const heartIcon = document.getElementById(`heart-icon-${productId}`);
        const heartBtn = document.querySelector(`.toggle-favorite-btn[data-product-id="${productId}"]`);

        if (heartIcon && heartBtn) {
            if (isFavorite) {
                heartIcon.classList.add('text-red-500', 'fill-red-500');
                heartIcon.classList.remove('text-gray-400');
                heartBtn.setAttribute('title', 'حذف از علاقه‌مندی‌ها');
            } else {
                heartIcon.classList.remove('text-red-500', 'fill-red-500');
                heartIcon.classList.add('text-gray-400');
                heartBtn.setAttribute('title', 'افزودن به علاقه‌مندی‌ها');
            }
        }
    }

    function toggleFavorite(productId) {
        const heartIcon = document.getElementById(`heart-icon-${productId}`);
        const originalClass = heartIcon.className;

        heartIcon.className = 'size-4 md:size-5 animate-pulse text-gray-400';

        fetch(`/dashboard/favorite/toggle/${productId}/`, {
            method: 'POST',
            headers: {
                'X-CSRFToken': csrfToken,
                'Content-Type': 'application/json',
            }
        })
        .then(response => response.json())
        .then(data => {
            if (data.success) {
                updateFavoriteIcon(productId, data.is_favorite);
                showToast(
                    data.is_favorite
                    ? 'محصول به علاقه‌مندی‌ها اضافه شد ✓'
                    : 'محصول از علاقه‌مندی‌ها حذف شد',
                    data.is_favorite ? 'success' : 'info'
                );
            } else {
                showToast('خطا در انجام عملیات', 'error');
                heartIcon.className = originalClass;
            }
        })
        .catch(error => {
            console.error('Error:', error);
            showToast('خطا در ارتباط با سرور', 'error');
            heartIcon.className = originalClass;
        });
    }

    function checkFavorite(productId) {
        fetch(`/dashboard/favorite/check-batch/${productId}/`, {
            method: 'POST',
            headers: {
                'X-CSRFToken': csrfToken,
                'Content-Type': 'application/json',
            },
            body: JSON.stringify({ product_id: productId })
        })
        .then(response => response.json())
        .then(data => {
            if (data.success) {
                updateFavoriteIcon(productId, data.is_favorite);
            }
        })
        .catch(error => {
            console.error(`Error checking favorite for product ${productId}:`, error);
        });
    }

    document.addEventListener('click', function(e) {
        const toggleBtn = e.target.closest('.toggle-favorite-btn');
        if (toggleBtn) {
            e.preventDefault();
            const productId = toggleBtn.getAttribute('data-product-id');
            toggleFavorite(productId);
        }
    });

    const favoriteBtns = document.querySelectorAll('.toggle-favorite-btn');
    favoriteBtns.forEach(btn => {
        const productId = btn.getAttribute('data-product-id');
        checkFavorite(productId);
    });
});
