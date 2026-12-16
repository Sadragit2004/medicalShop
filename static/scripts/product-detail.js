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

function getProductStock() {
    const page = document.querySelector('.pd-page');
    const stock = page ? Number(page.dataset.productStock) : 0;
    return Number.isFinite(stock) ? stock : 0;
}


// ========================
// مدیریت تعداد سفارش و قیمت کل
// ========================
/* =====================================================
   مدیریت تعداد سفارش
   - پله خرید (step) از data-step خوانده می‌شود (مثلاً ۶ تا ۶ تا)
   - دکمه‌های انتخاب سریع به‌صورت داینامیک: step, 2×step, 3×step
   - + و − همیشه روی مضرب بعدی/قبلی پله می‌روند (حتی اگر کاربر عدد دلخواه تایپ کرده باشد)
   - نگه‌داشتن + یا − تعداد را پشت‌سر‌هم تغییر می‌دهد
   - تایپ آزاد؛ هنگام خروج از فیلد / Enter به نزدیک‌ترین مضرب مجاز گرد می‌شود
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
    const addButton = document.querySelector('.add-to-cart-desktop');

    if (!input || !countLabel || !decreaseButton || !increaseButton) return;

    const saleType = Number.parseInt(root.dataset.saleType, 10) || 1;
    const step = Math.max(1, Number.parseInt(root.dataset.step, 10) || 1);
    const perCarton = Math.max(1, Number.parseInt(root.dataset.perCarton, 10) || 1);
    const rawMax = Math.max(0, Number.parseInt(root.dataset.max, 10) || 0);
    // سقف سفارش = موجودی واقعی (نه گرد شده به پله). پله فقط گام افزایش/کاهش است.
    const maxAllowed = rawMax;
    const unitName = root.dataset.unitLabel || (saleType === 2 ? 'بسته' : 'عدد');
    const fa = n => Number(n).toLocaleString('fa-IR');

    let quantity = 0;
    let messageTimer = null;

    if (unitLabel) unitLabel.textContent = unitName;

    function normalizeDigits(value) {
        return String(value)
            .replace(/[۰-۹]/g, digit => String('۰۱۲۳۴۵۶۷۸۹'.indexOf(digit)))
            .replace(/[٠-٩]/g, digit => String('٠١٢٣٤٥٦٧٨٩'.indexOf(digit)))
            .replace(/[^0-9]/g, '');
    }

    function setLimitMessage(message, autoHideMs) {
        if (!limitMessage) return;
        clearTimeout(messageTimer);
        limitMessage.textContent = message || '';
        limitMessage.hidden = !message;
        if (message && autoHideMs) {
            messageTimer = setTimeout(() => {
                limitMessage.hidden = true;
                limitMessage.textContent = '';
            }, autoHideMs);
        }
    }

    function maxMessage() {
        return `حداکثر تعداد قابل سفارش ${fa(maxAllowed)} ${unitName} است.`;
    }

    function getPricedQuantity(value) {
        return saleType === 2 ? value * perCarton : value;
    }

    // ---------- دکمه‌های انتخاب سریع (داینامیک) ----------
    const quickValues = [1, 2, 3]
        .map(m => m * step)
        .filter(v => v <= maxAllowed);

    const quickButtons = quickValues.map(value => {
        const button = document.createElement('button');
        button.type = 'button';
        button.className = 'pd-order-quick-btn';
        button.dataset.quickQuantity = String(value);
        button.textContent = fa(value);
        button.addEventListener('click', () => setQuantity(value, { snap: false }));
        if (quickBox) quickBox.appendChild(button);
        return button;
    });

    // ---------- به‌روزرسانی نمایش ----------
    function updateSummary(writeInput = true) {
        if (writeInput) input.value = String(quantity);
        countLabel.textContent = fa(quantity);

        const nextStep = Math.floor(quantity / step) * step + step;
        decreaseButton.disabled = quantity <= 0;
        increaseButton.disabled = maxAllowed <= 0 || nextStep > maxAllowed;

        quickButtons.forEach(button => {
            const quickValue = Number.parseInt(button.dataset.quickQuantity, 10);
            const active = quantity === quickValue;
            button.classList.toggle('is-active', active);
            button.setAttribute('aria-pressed', active ? 'true' : 'false');
        });

        if (addButton) {
            addButton.dataset.quantity = String(quantity);
            addButton.disabled = quantity <= 0 || maxAllowed <= 0;
        }

        updateTotalPrice(getPricedQuantity(quantity));
    }

    // گرد کردن به نزدیک‌ترین مضرب پله (حداقل یک پله اگر عدد مثبت است)
    function snapQuantity(value) {
        let parsed = Number.parseInt(value, 10);
        if (!Number.isFinite(parsed) || parsed <= 0 || maxAllowed <= 0) return 0;
        parsed = Math.min(parsed, maxAllowed);
        let snapped = Math.round(parsed / step) * step;
        if (snapped < step) snapped = Math.min(step, maxAllowed);
        if (snapped > maxAllowed) snapped = maxAllowed;
        return snapped;
    }

    function setQuantity(value, options = {}) {
        quantity = options.snap === false
            ? Math.max(0, Math.min(Number.parseInt(value, 10) || 0, maxAllowed))
            : snapQuantity(value);
        if (options.clearMessage !== false) setLimitMessage('');
        updateSummary(options.writeInput !== false);
    }

    // ---------- + و − ----------
    function changeQuantity(direction) {
        if (maxAllowed <= 0) {
            setLimitMessage('در حال حاضر موجودی قابل سفارش برای این محصول وجود ندارد.');
            return false;
        }

        let next;
        if (direction > 0) {
            // مضرب بعدی پله (اگر عدد تایپ‌شده مضرب نیست، به مضرب بالاتر می‌رود)
            next = Math.floor(quantity / step) * step + step;
            // اجازه خرید باقی‌مانده‌ی کمتر از یک پله (مثلاً موجودی ۶ با پله ۵)
            if (next > maxAllowed && quantity < maxAllowed) {
                next = maxAllowed;
            }
        } else {
            // مضرب قبلی پله (اگر روی مقدار باقی‌مانده بودیم، به مضرب پایین‌تر برگرد)
            next = Math.ceil(quantity / step) * step - step;
            if (next < 0) next = 0;
        }

        if (next > maxAllowed) {
            setLimitMessage(maxMessage(), 2500);
            return false;
        }

        setQuantity(Math.max(0, next), { snap: false });
        return true;
    }

    // نگه‌داشتن دکمه = تکرار خودکار
    function bindHold(button, direction) {
        let delayTimer = null;
        let repeatTimer = null;

        const stop = () => {
            clearTimeout(delayTimer);
            clearInterval(repeatTimer);
            delayTimer = repeatTimer = null;
        };

        button.addEventListener('pointerdown', event => {
            if (button.disabled) return;
            if (event.pointerType === 'mouse' && event.button !== 0) return;
            event.preventDefault();

            changeQuantity(direction);

            delayTimer = setTimeout(() => {
                repeatTimer = setInterval(() => {
                    if (button.disabled || !changeQuantity(direction)) stop();
                }, 110);
            }, 420);
        });

        ['pointerup', 'pointerleave', 'pointercancel'].forEach(name => button.addEventListener(name, stop));
        button.addEventListener('contextmenu', event => event.preventDefault());

        // پشتیبانی از کیبورد (Enter / Space) که pointerdown ندارد
        button.addEventListener('click', event => {
            if (event.detail === 0) changeQuantity(direction);
        });
    }

    bindHold(decreaseButton, -1);
    bindHold(increaseButton, 1);

    // ---------- تایپ دستی ----------
    input.addEventListener('focus', () => {
        setTimeout(() => input.select(), 0);
    });

    input.addEventListener('input', () => {
        let cleanValue = normalizeDigits(input.value).replace(/^0+(?=\d)/, '');

        if (maxAllowed <= 0) {
            input.value = '';
            quantity = 0;
            setLimitMessage('در حال حاضر موجودی قابل سفارش برای این محصول وجود ندارد.');
            updateSummary(false);
            return;
        }

        let parsed = cleanValue === '' ? 0 : Number.parseInt(cleanValue, 10);

        if (parsed > maxAllowed) {
            parsed = maxAllowed;
            cleanValue = String(maxAllowed);
            setLimitMessage(maxMessage(), 2500);
        } else {
            setLimitMessage('');
        }

        if (input.value !== cleanValue) input.value = cleanValue;
        quantity = parsed;
        updateSummary(false);
    });

    // با خروج از فیلد، عدد به نزدیک‌ترین مضرب مجاز تنظیم می‌شود
    input.addEventListener('blur', () => {
        const typed = Number.parseInt(normalizeDigits(input.value), 10) || 0;
        const snapped = snapQuantity(typed);
        setQuantity(snapped, { snap: false, clearMessage: false });

        if (typed > 0 && snapped !== typed && snapped > 0 && step > 1) {
            setLimitMessage(`تعداد به نزدیک‌ترین مضرب ${fa(step)} یعنی ${fa(snapped)} ${unitName} تنظیم شد.`, 3000);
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

    // ---------- شروع ----------
    // مقدار اولیه = یک پله (حداقل تعداد قابل سفارش) تا دکمه «افزودن به سبد»
    // از همان ابتدا فعال باشد. قبلاً مقدار ۰ بود و همین باعث می‌شد دکمه
    // با وجود موجودی محصول، غیرفعال (خاکستری) نمایش داده شود.
    const initialQuantity = maxAllowed > 0 ? snapQuantity(step) : 0;
    setQuantity(initialQuantity, { snap: false });
    if (maxAllowed <= 0) {
        setLimitMessage('در حال حاضر موجودی قابل سفارش برای این محصول وجود ندارد.');
    }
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

// تابع عمومی برای افزودن به سبد خرید
function addToCart(productId, quantity, detail) {
    // بررسی مجدد موجودی قبل از افزودن به سبد
    if (getProductStock() <= 0) {
        showToast('متاسفانه این محصول موجود نمی‌باشد', 'error');
        return;
    }

    const formData = new FormData();
    formData.append('product_id', productId);
    formData.append('quantity', quantity);
    if (detail) {
        formData.append('detail', detail);
    }
    formData.append('csrfmiddlewaretoken', document.querySelector('[name=csrfmiddlewaretoken]').value);

    fetch('/cart/add/', {
        method: 'POST',
        body: formData
    })
    .then(response => response.json())
    .then(data => {
        if (data.success) {
            window.location.href = '/order/cart';
            return;
        }

        showToast(data.error || 'خطا در افزودن به سبد خرید', 'error');
    })
    .catch(error => {
        console.error('Error:', error);
        showToast('خطا در ارتباط با سرور', 'error');
    });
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

    // ========================
    // مدیریت دکمه‌های خرید
    // ========================
    const desktopAddToCartBtn = document.querySelector('.add-to-cart-desktop');
    if (desktopAddToCartBtn) {
        desktopAddToCartBtn.addEventListener('click', function() {
            // جلوگیری از افزودن به سبد اگر موجودی صفر است
            if (getProductStock() <= 0) {
                showToast('متاسفانه این محصول موجود نمی‌باشد', 'error');
                return;
            }

            const productId = this.getAttribute('data-product-id');
            // مقدار نهایی و تأییدشده (مضرب پله) که stepper در dataset نگه می‌دارد
            const quantity = parseInt(this.dataset.quantity, 10) || 0;

            if (quantity <= 0) {
                showToast('ابتدا تعداد سفارش را انتخاب کنید.', 'error');
                return;
            }

            const selectedSizeElement = document.getElementById('selected-size');
            const selectedSize = selectedSizeElement ? selectedSizeElement.value : '';
            addToCart(productId, quantity, selectedSize);
        });
    }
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
