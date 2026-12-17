rich => {
  if (!document.body || document.readyState === 'loading') return false;
  const visual = rich === 'visual';
  const layout = visual || rich === 'layout';
  const pointer = layout || rich === 'pointer';
  const keyboard = pointer || rich === 'keyboard';
  const widgets = keyboard || rich === 'widgets';
  const structured = widgets || rich === 'structured';
  const clean = s => (s || '').replace(/\s+/g,' ').trim();
  const shown = el => el.checkVisibility({opacityProperty:true,visibilityProperty:true}) &&
    [...el.getClientRects()].some(r => r.width > 1 && r.height > 1);
  const clipped = el => {
    for(let p=el.parentElement; p; p=p.parentElement) {
      const css=getComputedStyle(p);
      if ((['hidden','clip'].includes(css.overflowX) && p.clientWidth<2) ||
          (['hidden','clip'].includes(css.overflowY) && p.clientHeight<2)) return true;
    }
    return false;
  };
  const glyph = el => !el.childElementCount && /^[+−–-]$/.test(clean(el.innerText));
  const symbol = el => getComputedStyle(el).backgroundImage.match(/\/(folder-closed|folder|file)\.(?:png|svg|gif)/)?.[1];
  const treeLabel = el => [...el.children].find(child => shown(child) && symbol(child));
  const disclosure = el => el.parentElement?.matches('li') && el.nextElementSibling &&
    symbol(el.nextElementSibling)?.startsWith('folder') && getComputedStyle(el).cursor === 'pointer';
  const slider = el => el.matches('input[type=range],[role=slider],.ui-slider-handle');
  const artwork = el => getComputedStyle(el).content.match(/\/([\w-]+)\.(?:png|svg|gif)/)?.[1];
  const rowLabel = el => el.matches('li label,tr label,[role=row] label') && !el.control;
  const customCheck = el => {
    if (!el.matches('input[type=checkbox]') || !el.closest('li,tr,[role=row]')) return false;
    const label = el.nextElementSibling;
    return label?.matches('label') && shown(label) && getComputedStyle(label).backgroundImage !== 'none'
      && el.checkVisibility({visibilityProperty:true}) && el.offsetWidth > 1 && el.offsetHeight > 1;
  };
  const generated = el => ['::before','::after'].map(p => getComputedStyle(el,p).content)
    .filter(s => s.startsWith('"')).map(s => s.slice(1,-1)).join(' ');
  const reorder = el => el.matches('li.ui-sortable-handle,li[draggable=true],[role=listitem][draggable=true]');
  const diagram = el => !!el.ownerSVGElement && el.matches('text,circle,rect,polygon,ellipse,path') &&
    !el.closest('button,a,[role=button],defs,clipPath,mask') && getComputedStyle(el).fill !== 'none';
  const swatch = el => el.matches('div:empty,span:empty,td:empty') &&
    getComputedStyle(el).backgroundColor !== 'rgba(0, 0, 0, 0)';
  const textRun = el => el.matches('div,p,blockquote,pre') && !el.closest('li,button,nav,header,footer') &&
    !el.querySelector('div,p,button,a,input,select,textarea,ul,table') && getComputedStyle(el).userSelect !== 'none'
    && clean(el.innerText).length > 0;
  const format = el => {
    const style = ['bold','italic','underline','strike'].find(k => el.matches('button.ql-'+k));
    if (style) return style;
    if (el.matches('.ql-color .ql-picker-label')) return 'text color palette';
    if (el.matches('.ql-color .ql-picker-item')) return 'text color '+getComputedStyle(el).backgroundColor;
    return '';
  };
  const slots = new Map();
  if (widgets) {
    // Time labels next to equally divided, empty grid cells. Mark overlaid appointments by geometry.
    for (const label of document.body.querySelectorAll('span,div,td,th')) {
      if (label.childElementCount || !shown(label)) continue;
      const time = clean(label.innerText).match(/^(\d{1,2})(?::00)?\s*(am|pm)$/i);
      if (!time || !label.nextElementSibling) continue;
      const cells = [...label.nextElementSibling.children].filter(shown);
      if (![2,3,4,6,12].includes(cells.length) || cells.some(c => c.childElementCount || clean(c.innerText))) continue;
      const layer = label.parentElement.parentElement;
      const blocks = [...layer.children].filter(e => shown(e) && getComputedStyle(e).position === 'absolute');
      cells.forEach((cell,j) => {
        const r = cell.getBoundingClientRect();
        const covered = blocks.find(e => {
          const b = e.getBoundingClientRect(), x = r.x+r.width/2, y = r.y+r.height/2;
          return b.left<x && b.right>x && b.top<y && b.bottom>y;
        });
        const minutes = 60/cells.length;
        const start = time[1]+':'+String(minutes*j).padStart(2,'0')+time[2];
        slots.set(cell, {start, minutes, busy: Boolean(covered)});
      });
    }
  }
  const controls = 'a,button,input:not([type=hidden]),textarea,select,summary,[contenteditable=true],' +
    '[role=button],[role=link],[role=tab],[role=option],[role=menuitem],[role=checkbox],[role=combobox],[tabindex="0"]';
  const nodes = [...document.body.querySelectorAll('*')].filter(el => {
    if ((!shown(el) && !(keyboard && customCheck(el))) || el.closest('option,script,style,[inert]')) return false;
    if (rich && clipped(el)) return false;
    if (layout && (diagram(el) || swatch(el))) return true;
    if (pointer && (reorder(el) || textRun(el) || format(el))) return true;
    if (keyboard && rowLabel(el)) return true;
    if (widgets && (slots.has(el) || slider(el) || artwork(el))) return true;
    if (structured) {
      if (el.matches('[role=menu],li:has(> [role=menuitem])') || (el.matches('li') && treeLabel(el))) return false;
      if (disclosure(el) || (symbol(el) && getComputedStyle(el).cursor === 'pointer')) return true;
    }
    if (el.matches(controls)) return true;
    const css = getComputedStyle(el);
    if (rich && (glyph(el) || (el.matches('li') && css.cursor === 'pointer'))) return true;
    if (el.onclick || (css.cursor === 'pointer' &&
        (getComputedStyle(el.parentElement).cursor !== 'pointer' || css.content.startsWith('url(')))) return true;
    return false;
  });
  const placements = new Map();
  let preview = null;
  if (layout) {
    const groups = new Map();
    for (const el of nodes) {
      const shape = diagram(el), color = swatch(el);
      if (!(shape || color || reorder(el) || el.matches('input[type=checkbox]') ||
            (textRun(el) && getComputedStyle(el).position === 'absolute'))) continue;
      const r = el.getBoundingClientRect(), x = Math.round(r.x+r.width/2), y = Math.round(r.y+r.height/2);
      const css = getComputedStyle(el);
      let note = ' center=('+x+','+y+')';
      if (shape || color) {
        note += ' size='+Math.round(r.width)+'x'+Math.round(r.height)+' fill='+(shape ? css.fill : css.backgroundColor);
        if (visual && el.matches('text')) note += ' font-size='+css.fontSize;
        if (el.matches('polygon')) note += ' vertices='+el.points.numberOfItems;
      }
      placements.set(el,note);
      const block = visual && el.matches('input[type=checkbox]') && el.closest('table,fieldset,div,section,form');
      const group = el.ownerSVGElement || block || el.parentElement;
      if (!groups.has(group)) groups.set(group, []);
      groups.get(group).push({el,x,y});
    }
    for (const group of groups.values()) {
      const axis = key => [...new Set(group.map(p=>p[key]))].sort((a,b)=>a-b);
      const xs = axis('x'), ys = axis('y');
      if (xs.length < 2 || ys.length < 2 || xs.length*ys.length !== group.length) continue;
      if (new Set(group.map(p=>p.x+','+p.y)).size !== group.length) continue;
      if (visual && group.length <= 144 && group.every(p=>p.el.matches('input[type=checkbox]'))) {
        const nearby = [...document.images].filter(el=>shown(el) && !clipped(el)).map(el=>el.getBoundingClientRect())
          .filter(r=>r.x>=0 && r.y>=0 && r.right<=innerWidth && r.bottom<=innerHeight &&
            r.width*r.height<=250000 && r.width>=xs.length*4 && r.height>=ys.length*4 &&
            Math.abs(r.width/r.height*ys.length/xs.length-1)<.25 &&
            r.y<ys.at(-1) && r.bottom>ys[0] && (r.right<xs[0] || r.left>xs.at(-1)));
        if (nearby.length===1) {
          const {x,y,width,height}=nearby[0];
          preview={clip:{x,y,width,height}, columns:xs.length, rows:ys.length, side:x<xs[0]?'left':'right'};
        }
      }
      for (const {el,x,y} of group) placements.set(el,placements.get(el)+
        ' row='+(1+ys.indexOf(y))+'/'+ys.length+' column='+(1+xs.indexOf(x))+'/'+xs.length);
    }
  }
  const items = nodes.map((el,i) => {
    const tag = el.localName;
    const type = tag === 'input' ? el.type : '';
    const icon = artwork(el);
    const label = el.getAttribute('aria-label') || [...(el.labels || [])].filter(shown).map(l => l.innerText).join(' ')
      || el.getAttribute('alt') || el.title || icon || (keyboard && tag === 'button' ? generated(el) : '');
    const text = clean(layout && el.matches('svg text') ? el.textContent : el.innerText).slice(0,200);
    let group = el.closest('tr,li,[role=row]') || el.parentElement;
    if (widgets && icon && !clean(group.innerText) && group.parentElement) group = group.parentElement;
    if (rich && glyph(el) && group.parentElement) group = group.parentElement;
    const icons = rich ? [...group.querySelectorAll('img[alt],img[title]')].filter(shown)
      .map(img => img.alt || img.title).join(', ') : '';
    const context = clean((visual ? (group.innerText || '') : group.innerText) + (icons ? ' (' + icons + ')' : '')).slice(0,240);
    const extra = {};
    if (placements.has(el)) extra.position = placements.get(el);
    if (pointer) {
      if (textRun(el)) {
        const selection = window.getSelection();
        extra.highlight = !selection.isCollapsed && selection.containsNode(el,true) ? clean(selection.toString()).slice(0,200) : '';
      }
      if (reorder(el)) extra.movable = true;
      if (format(el)) {
        extra.format = format(el);
        extra.pressed = el.matches('[aria-pressed=true],.ql-active');
      }
    }
    if (keyboard) {
      if (rowLabel(el)) extra.inline = true;
      if (el === document.activeElement) extra.focused = true;
      if (el.matches('a.selected,[aria-current=page]')) extra.current = true;
    }
    if (widgets) {
      if (slots.has(el)) extra.slot = slots.get(el);
      if (slider(el)) {
        const output = el.closest('.ui-slider')?.nextElementSibling;
        const reading = el.getAttribute('aria-valuenow') ?? el.value ?? (output && shown(output) ? clean(output.innerText) : '');
        extra.slider = String(reading);
      }
      if (tag === 'select' && el.multiple) extra.selected = [...el.selectedOptions].map(o => o.label);
      if (tag === 'textarea' && el.scrollHeight > el.clientHeight + 1) {
        extra.scroll = Math.round(100*el.scrollTop/(el.scrollHeight-el.clientHeight));
        if (extra.scroll === 100) extra.tail = el.value.slice(-180);
      }
      if (icon) extra.pressed = el.matches('[aria-pressed=true],.active');
    }
    if (structured) {
      if (disclosure(el)) {
        extra.disclosure = symbol(el.nextElementSibling) === 'folder-closed' ? 'expand' : 'collapse';
        extra.branch = clean(el.nextElementSibling.innerText);
      } else if (symbol(el)) {
        extra.entry = symbol(el).startsWith('folder') ? 'folder' : 'file';
      }
      if (el.matches('[role=menuitem]') && (el.getAttribute('aria-haspopup') === 'true' ||
          [...el.children].some(child => shown(child) && child.matches('[class*=caret],[class*=carat]')))) {
        extra.submenu = true;
      }
    }
    if (rich) {
      const row = el.closest('tr');
      if (row && row.closest('table')) {
        const headers = [...row.closest('table').querySelectorAll('thead th')].filter(shown);
        const cells = [...row.cells].filter(shown);
        if (headers.length === cells.length && headers.length) extra.fields = headers.map((h,j) =>
          [clean(h.innerText).slice(0,60), clean(cells[j].innerText).slice(0,150)]);
      }
      if (el.readOnly) extra.readOnly=true;
      if (tag !== 'select' && [...el.querySelectorAll('select')].some(clipped)) extra.dropdown=true;
      if (el.matches('[aria-current=true],[aria-current=page],[aria-selected=true]')) extra.current=true;
    }
    const checked = ['checkbox','radio'].includes(type) ? String(el.checked) : el.getAttribute('aria-checked');
    const editable = (tag === 'textarea' || (tag === 'input' &&
      ['text','search','email','number','date','time','url','tel'].includes(type))) && !el.readOnly;
    const value = tag === 'select' ? el.selectedOptions[0]?.label :
      ['password','hidden','file'].includes(type) ? '' : el.value;
    return {
      ...extra, ref:String(i+1), tag, type, role:el.getAttribute('role') || '',
      label:clean(label).slice(0,130), placeholder:el.placeholder || '',
      text:tag === 'select' ? '' : text, context:context === text ? '' : context,
      value:String(value ?? '').slice(0,800), checked:checked || '',
      disabled:el.matches(':disabled,[aria-disabled=true]'), editable,
      options:tag === 'select' ? [...el.options].map(o => o.label) : []
    };
  });
  const canvases = visual ? [...document.querySelectorAll('canvas')].filter(el=>shown(el) && !clipped(el) &&
    !['fixed','absolute'].includes(getComputedStyle(el).position)).map(el=>el.getBoundingClientRect())
    .filter(r=>r.x>=0 && r.y>=0 && r.right<=innerWidth && r.bottom<=innerHeight &&
      r.width>=12 && r.height>=12 && r.width*r.height<=250000).slice(0,3)
    .map(({x,y,width,height})=>({x,y,width,height})) : [];
  return {nodes, preview, canvases, view:{body:document.body.innerText.trim().slice(0,12000), items}};
}
