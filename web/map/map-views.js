/* Alternate views share the same KEM projection and selection callbacks. */
(function(root,factory){const api=factory();if(typeof module==='object'&&module.exports)module.exports=api;if(root)root.LandscapeViews=api;})(typeof window!=='undefined'?window:null,function(){
  'use strict';
  const NS='http://www.w3.org/2000/svg';
  const descriptions={cards:'Original · spacious family cards with descriptions a click away.',table:'Compact table · fastest to scan, with every KEM in one list.',branches:'Branch map · shows the browsing hierarchy from areas to families to schemes.',network:'Relationship network · emphasizes documented connections, with schemes grouped by area.'};
  function svgEl(tag,attributes={},text){const node=document.createElementNS(NS,tag);for(const [k,v] of Object.entries(attributes))node.setAttribute(k,String(v));if(text!==undefined)node.textContent=text;return node;}
  function el(tag,cls,text){const n=document.createElement(tag);if(cls)n.className=cls;if(text!==undefined)n.textContent=text;return n;}
  // Presentation aliases only: exact scheme identities and catalogue names stay
  // canonical. sntrup/ntrulpr are the NTRU Prime project's own abbreviations.
  const shortNames={mr39:'MinRank (MR39)',sntrup:'sntrup',ntrulpr:'ntrulpr','classic-mceliece':'McEliece',
    'rsa-kem':'RSA-KEM','teaching-dh-kem':'Finite-field DH','dhkem-x25519':'ECDH',hqc:'HQC'};
  // Expansions follow FIPS 203, bikesuite.org, and the HQC/RQC authors' names
  // in https://arxiv.org/abs/1612.05572; they do not claim standard compliance.
  const expandedNames={'ml-kem':'Module-lattice-based key-encapsulation mechanism',
    hqc:'Hamming Quasi-Cyclic',bike:'Bit Flipping Key Encapsulation',
    rqc:'Rank Quasi-Cyclic'};
  function schemeNames(scheme){return {short:shortNames[scheme.id]||scheme.name,full:expandedNames[scheme.id]||scheme.name};}
  function dismissFullNames(container) {
    const open=container.querySelectorAll('.region-point.is-name-open');
    for(const button of open){button.querySelector('.map-full-name').hidden=true;button.classList.remove('is-name-open');}
    return open.length>0;
  }
  function attachFullName(button, name) {
    const full=el('span','map-full-name',name); full.hidden=true;
    // The button's accessible name already includes the full name.
    full.setAttribute('aria-hidden','true'); button.append(full);
    const hide=()=>{full.hidden=true;button.classList.remove('is-name-open');};
    const show=()=>{
      const field=button.parentElement;if(!field||button.hidden)return;
      dismissFullNames(field.parentElement.parentElement);
      full.style.maxWidth=`${Math.max(120,Math.min(260,field.clientWidth-16))}px`;
      full.hidden=false;button.classList.add('is-name-open');
      const point=button.getBoundingClientRect(),bounds=field.getBoundingClientRect();
      const size=full.getBoundingClientRect();
      const left=Math.max(bounds.left+8,Math.min(bounds.right-size.width-8,point.left+13-size.width/2));
      full.style.left=`${left-point.left}px`;
      full.style.top=`${point.top-size.height+4>=8 ? 4-size.height : 22}px`;
    };
    button.addEventListener('pointerenter',event=>{if(event.pointerType!=='touch')show();});
    button.addEventListener('pointerleave',()=>{
      const active=button.getRootNode?.().activeElement||document.activeElement;
      if(active!==button)hide();
    });
    button.addEventListener('focus',show);button.addEventListener('blur',hide);
    button.addEventListener('click',hide);
  }
  function grouped(entries,domains,families){const fm=new Map(families.map(f=>[f.id,f]));return domains.map(d=>({...d,entries:entries.filter(s=>fm.get(s.family).domain===d.id)})).filter(d=>d.entries.length);}
  function treeGeometry(entries,domains,families,width=1120){
    const groups=grouped(entries,domains,families),compact=width<850;
    const nodes=[],labels=[],edges=[];let y=compact?30:42;
    if(compact){
      for(const group of groups){labels.push({kind:'domain',text:group.name,x:20,y:y+4});y+=26;const start=y;
        for(const scheme of group.entries){nodes.push({id:scheme.id,x:37,y,w:width-57,h:46,subtitle:families.find(f=>f.id===scheme.family).name});edges.push({x1:22,y1:start+23,x2:37,y2:y+23});y+=54;}
        y+=18;
      }
      return {width,height:y,nodes,labels,edges,compact};
    }
    for(const group of groups){const groupStart=y;const familyCenters=[];
      for(const family of families.filter(f=>f.domain===group.id)){
        const children=group.entries.filter(s=>s.family===family.id);if(!children.length)continue;const start=y;
        for(const scheme of children){nodes.push({id:scheme.id,x:747,y,w:350,h:30});y+=36;}
        const center=(start+y-6)/2;
        labels.push({kind:'family',text:family.name,x:410,y:center});familyCenters.push(center);
        for(const node of nodes.filter(n=>children.some(s=>s.id===n.id)))edges.push({x1:675,y1:center,x2:747,y2:node.y+15});
      }
      const center=(groupStart+y-6)/2;
      labels.push({kind:'domain',text:group.name,x:155,y:center});
      familyCenters.forEach(fy=>edges.push({x1:335,y1:center,x2:395,y2:fy}));
      edges.push({x1:100,y1:0,x2:140,y2:center,root:true});y+=18;
    }
    const height=Math.max(240,y+10);edges.filter(e=>e.root).forEach(e=>e.y1=height/2);
    labels.push({kind:'root',text:'KEMs',x:40,y:height/2});
    return {width:1120,height,nodes,labels,edges,compact};
  }
  function networkGeometry(entries,domains,families,width=1120){
    const groups=grouped(entries,domains,families);const compact=width<900,nodes=[],regions=[];
    if(compact){let top=14;for(const group of groups){const columns=width<420?1:2,rows=Math.ceil(group.entries.length/columns),h=50+rows*68;
      regions.push({id:group.id,name:group.name,x:10,y:top,w:width-20,h});
      group.entries.forEach((s,i)=>{const col=i%columns,row=Math.floor(i/columns),w=(width-56-(columns-1)*16)/columns;nodes.push({id:s.id,domain:group.id,x:28+col*(w+16),y:top+42+row*68,w,h:50});});top+=h+14;}
      return {width,height:top,nodes,regions,compact};
    }
    const templates={
      lattices:{x:14,y:14,w:690,h:356,positions:[[350,80],[120,162],[580,162],[350,310],[120,270],[580,270]],nodeWidth:206},
      codes:{x:724,y:14,w:382,h:516,positions:[[915,95],[915,225],[915,350],[915,475]],nodeWidth:282},
      'number-theory':{x:14,y:388,w:690,h:142,positions:[[127,468],[355,468],[583,468]],nodeWidth:206}
    };
    for(const group of groups){const t=templates[group.id];regions.push({id:group.id,name:group.name,x:t.x,y:t.y,w:t.w,h:t.h});group.entries.forEach((s,i)=>{const [x,y]=t.positions[i];nodes.push({id:s.id,domain:group.id,x:x-t.nodeWidth/2,y:y-25,w:t.nodeWidth,h:50});});}
    return {width:1120,height:546,nodes,regions,compact};
  }
  function wrap(text,limit){const lines=[];let line='';for(const word of text.split(' ')){if(line&&(line+' '+word).length>limit){lines.push(line);line=word;}else line+=(line?' ':'')+word;}if(line)lines.push(line);return lines;}
  function schemeNode(geo,scheme,options,network){
    const isScored=options.scored.has(scheme.id),isHighlighted=options.highlights.has(scheme.id);
    const g=svgEl('g',{'class':`map-point${isHighlighted?' has-highlight':''}`,role:'button',tabindex:'0','data-scheme':scheme.id,'aria-label':`${scheme.name}${isScored?', scored':''}${isHighlighted?', highlighted':''}. View details.`,'aria-pressed':String(options.selected===scheme.id)});
    g.append(svgEl('title',{},scheme.name),svgEl('rect',{x:geo.x,y:geo.y,width:geo.w,height:geo.h,rx:7,'class':'point-box'}));
    const badgeWidth=isScored&&!network?58:0;const limit=Math.max(12,Math.floor((geo.w-26-badgeWidth)/7));
    const lines=wrap(scheme.name,limit);const text=svgEl('text',{x:geo.x+12,y:geo.y+geo.h/2-(lines.length-1)*7+(geo.subtitle?-5:4),'class':'point-label'});
    lines.forEach((line,i)=>text.append(svgEl('tspan',{x:geo.x+12,dy:i?14:0},line)));g.append(text);
    if(geo.subtitle)g.append(svgEl('text',{x:geo.x+12,y:geo.y+geo.h-7,'class':'point-subtitle'},geo.subtitle));
    if(isScored){const bx=geo.x+geo.w-56,by=network?geo.y-7:geo.y+geo.h/2-8;g.append(svgEl('rect',{x:bx,y:by,width:50,height:16,rx:5,'class':'scored-pill'}),svgEl('text',{x:bx+25,y:by+11,'text-anchor':'middle','class':'scored-text'},'Scored'));}
    if(isHighlighted)g.append(svgEl('circle',{cx:geo.x+geo.w-5,cy:geo.y+geo.h-5,r:3,'class':'highlight-mark'}));
    const open=()=>options.select(scheme.id,true);g.addEventListener('click',open);g.addEventListener('keydown',e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();open();}});return g;
  }
  function table(container,entries,options){
    const fm=new Map(options.families.map(f=>[f.id,f])),dm=new Map(options.domains.map(d=>[d.id,d]));
    const panel=el('div','compact-panel'),table=el('table','scheme-table'),head=el('thead'),row=el('tr');
    for(const text of ['KEM','Family','Collection']){const cell=el('th','',text);cell.scope='col';row.append(cell);}head.append(row);table.append(head);
    const body=el('tbody');for(const s of entries){const tr=el('tr');const name=el('td'),button=el('button','table-scheme',s.name);button.type='button';button.dataset.scheme=s.id;button.setAttribute('aria-pressed',String(options.selected===s.id));button.addEventListener('click',()=>options.select(s.id,true));name.append(button);
      const family=fm.get(s.family),info=el('td','table-family');info.append(el('span','',family.name),el('small','',dm.get(family.domain).name));
      const state=el('td','table-status');if(options.scored.has(s.id))state.append(el('span','scored-badge','Scored'));if(options.highlights.has(s.id))state.append(el('span','highlight-badge','Highlighted'));if(!state.childNodes.length)state.append(el('span','unscored-label','Mapped'));
      tr.append(name,info,state);body.append(tr);
    }table.append(body);panel.append(table);container.append(panel);
  }
  function branches(container,entries,options){
    const geo=treeGeometry(entries,options.domains,options.families,container.clientWidth||1120),svg=svgEl('svg',{viewBox:`0 0 ${geo.width} ${geo.height}`,'class':'branch-svg',role:'group','aria-label':'KEM areas, families and schemes'});
    svg.append(svgEl('title',{},'KEM branch map. Grouping does not establish independent security.'));
    for(const edge of geo.edges){const mid=(edge.x1+edge.x2)/2;svg.append(svgEl('path',{d:`M ${edge.x1} ${edge.y1} C ${mid} ${edge.y1}, ${mid} ${edge.y2}, ${edge.x2} ${edge.y2}`,'class':'tree-edge'}));}
    for(const item of geo.labels){const text=svgEl('text',{x:item.x,y:item.y,'class':`tree-${item.kind}`});const lines=wrap(item.text,item.kind==='domain'?23:40);lines.forEach((line,i)=>text.append(svgEl('tspan',{x:item.x,dy:i?15:0},line)));svg.append(text);}
    const sm=new Map(entries.map(s=>[s.id,s]));for(const n of geo.nodes)svg.append(schemeNode(n,sm.get(n.id),options,false));container.append(svg);
  }
  function network(container,entries,options){
    const geo=networkGeometry(entries,options.domains,options.families,options.width||container.clientWidth||1120),svg=svgEl('svg',{viewBox:`0 0 ${geo.width} ${geo.height}`,'class':'network-svg',role:'group','aria-label':'KEM relationship network'});
    svg.append(svgEl('title',{},'Documented relationships between KEMs. Position and distance are for layout only.'));
    for(const region of geo.regions){svg.append(svgEl('rect',{x:region.x,y:region.y,width:region.w,height:region.h,rx:13,'class':`network-region area-${region.id}`}));svg.append(svgEl('text',{x:region.x+18,y:region.y+25,'class':'network-heading'},region.name));}
    const nodes=new Map(geo.nodes.map(n=>[n.id,n])),edgeElements=[];
    for(const relation of options.relationships){const a=nodes.get(relation.from),b=nodes.get(relation.to);if(!a||!b)continue;
      const x1=a.x+a.w/2,y1=a.y+a.h/2,x2=b.x+b.w/2,y2=b.y+b.h/2;
      let cx=(x1+x2)/2,cy=(y1+y2)/2;
      if(!geo.compact&&Math.abs(x1-x2)<2)cx+=Math.abs(y1-y2)>180?315:115;
      else if(!geo.compact&&Math.abs(y1-y2)<2)cy-=45;
      const path=svgEl('path',{d:`M ${x1} ${y1} Q ${cx} ${cy}, ${x2} ${y2}`,'class':'relationship-edge'});path.append(svgEl('title',{},relation.label));svg.append(path);edgeElements.push({path,relation});
    }
    const emphasize=id=>edgeElements.forEach(({path,relation})=>{const active=relation.from===id||relation.to===id;path.classList.toggle('edge-active',Boolean(id)&&active);path.classList.toggle('edge-muted',Boolean(id)&&!active);});
    const sm=new Map(entries.map(s=>[s.id,s]));for(const n of geo.nodes){const g=schemeNode(n,sm.get(n.id),options,true);g.addEventListener('pointerenter',()=>emphasize(n.id));g.addEventListener('pointerleave',()=>emphasize(null));g.addEventListener('focus',()=>emphasize(n.id));g.addEventListener('blur',()=>emphasize(null));svg.append(g);}container.append(svg);
    container.append(el('p','network-caption','Lines show documented comparisons or relationships. Distance does not measure security independence.'));
  }
  function regionGeometry(members, width, relationships = [], challenges = new Set(), rows = []) {
    // Put labels outside the two columns so they never obscure a comparison.
    // Filters that remove points fall back to a compact layout of their own.
    if (rows.length && rows.flat().filter(Boolean).length === members.length) {
      const centers = new Map(), gap = Math.max(16, Math.min(53, width * .105, width / 2 - 125));
      rows.forEach((row, index) => row.forEach((id, side) => {
        if (id) centers.set(id, {x:width/2 + (side ? gap : -gap), y:30 + index*54, preferLeft:!side});
      }));
      if (members.every(s => centers.has(s.id))) {
        return {height:rows.length*54+6, positions:members.map(s => centers.get(s.id))};
      }
    }
    // Add the MR39 comparison below the existing pair without reflowing the map.
    if (members.length === 3 && ['mr39','hqc','classic-mceliece'].every(id => members.some(s => s.id === id))) {
      const pair = members.filter(s => s.id !== 'mr39');
      const {height, positions} = regionGeometry(pair, width, relationships, challenges);
      const byId = new Map(pair.map((s,i) => [s.id, positions[i]]));
      byId.set('mr39', {x:byId.get('hqc').x, y:height - 22});
      return {height, positions:members.map(s => byId.get(s.id))};
    }
    const anchors = members.filter(s => challenges.has(s.id));
    const outer = members.filter(s => !challenges.has(s.id));
    const narrowDense = width < 330 && members.length > 16;
    // Small catalogues reserve lateral room for every name; dense catalogues
    // use that room for points and expose the remaining names on exploration.
    const rx = Math.max(70, Math.min(190, width / 2 - (members.length <= 16 ? 90 : 30)));
    // Space follows the catalogue size; a handful of schemes does not need
    // the large field reserved for a future, densely populated category.
    const ry = narrowDense ? Math.max(245, outer.length * 7)
      : members.length <= 16 ? 24 + members.length * 9 : Math.max(rx * .9, 168 + (members.length - 16) * 6);
    const height = 2 * (ry + 36), cx = width / 2, cy = height / 2;
    const placed = new Map(), ids = new Set(members.map(s => s.id));
    const adjacent = new Map(members.map(s => [s.id, []]));
    for (const edge of relationships) {
      if (ids.has(edge.from) && ids.has(edge.to)) {
        adjacent.get(edge.from).push(edge.to); adjacent.get(edge.to).push(edge.from);
      }
    }
    const distance = new Map(anchors.map(s => [s.id, 0]));
    const queue = anchors.map(s => s.id);
    for (let i = 0; i < queue.length; i++) {
      for (const neighbour of adjacent.get(queue[i])) if (!distance.has(neighbour)) {
        distance.set(neighbour, distance.get(queue[i]) + 1); queue.push(neighbour);
      }
    }
    const ring = (count, a, b, phase = -Math.PI / 2) => Array.from({length:count}, (_, i) => {
      const angle = phase + i * 2 * Math.PI / count;
      return {x:cx + a * Math.cos(angle), y:cy + b * Math.sin(angle)};
    });
    const core = anchors.length < 2 ? 0 : Math.min(67, (width / 2 - 30) * .44, ry * .65);
    if (narrowDense) {
      anchors.forEach((scheme,i) => placed.set(scheme.id, {x:cx,y:cy+(i-(anchors.length-1)/2)*90}));
    } else {
      ring(anchors.length, core, core, anchors.length === 2 ? Math.PI : -Math.PI / 2)
        .forEach((point, i) => placed.set(anchors[i].id, point));
    }

    const layers = [];
    let remaining = outer.length, fraction = 1;
    if (narrowDense && remaining) {
      // A tall ellipse leaves a clear central reading area on a narrow phone.
      // Equal arc-length spacing avoids bunching targets at its pointed ends.
      const samples = ring(1024, rx, ry), cumulative = [0];
      for (let i=1; i<=samples.length; i++) {
        const a = samples[i-1], b = samples[i%samples.length];
        cumulative.push(cumulative[i-1]+Math.hypot(b.x-a.x,b.y-a.y));
      }
      const slots = []; let sample = 0;
      for (let i=0; i<remaining; i++) {
        const target = i*cumulative.at(-1)/remaining;
        while (cumulative[sample+1] < target) sample++;
        const a = samples[sample], b = samples[(sample+1)%samples.length];
        const t = (target-cumulative[sample])/(cumulative[sample+1]-cumulative[sample]);
        slots.push({x:a.x+(b.x-a.x)*t,y:a.y+(b.y-a.y)*t});
      }
      layers.push({slots,count:remaining}); remaining = 0;
    }
    while (remaining > 0) {
      const a = rx * fraction, b = ry * fraction;
      const spacing = members.length <= 16 ? 48 : 34;
      const capacity = Math.max(1, Math.floor(2 * Math.PI * Math.sqrt((a*a+b*b)/2) / spacing));
      const count = Math.min(remaining, capacity);
      layers.unshift({slots:ring(capacity, a, b), count}); remaining -= count; fraction *= .65;
    }
    const ordered = [...outer].sort((a,b) =>
      ((distance.get(a.id) ?? Infinity) - (distance.get(b.id) ?? Infinity)) ||
      adjacent.get(b.id).length - adjacent.get(a.id).length || a.id.localeCompare(b.id));
    let index = 0;
    for (const layer of layers) {
      const slots = layer.slots, used = [];
      for (let n = 0; n < layer.count; n++) {
        const scheme = ordered[index++];
        const neighbours = adjacent.get(scheme.id).map(id => placed.get(id)).filter(Boolean);
        let choice = 0, best = Infinity;
        slots.forEach((slot, i) => {
          const clearance = Math.min(...[...placed.values()].map(p => Math.hypot(p.x-slot.x,p.y-slot.y)));
          // Unconnected examples spread evenly around the available ring;
          // they are not made to look like neighbours by a random placement.
          const cost = neighbours.length ? neighbours.reduce((sum,p) => sum + (p.x-slot.x)**2 + (p.y-slot.y)**2, 0) :
            used.length ? -Math.min(...used.map(p => (p.x-slot.x)**2 + (p.y-slot.y)**2)) : 0;
          const collisionPenalty = clearance < 26 ? 1e9 * (26-clearance) : 0;
          if (cost + collisionPenalty < best) { best = cost + collisionPenalty; choice = i; }
        });
        const chosen = slots.splice(choice, 1)[0]; used.push(chosen); placed.set(scheme.id, chosen);
      }
    }
    return {height, positions:members.map(s => placed.get(s.id))};
  }
  function positionRegions(container, data, options) {
    const expanded = Boolean(options.domain), schemes = new Map(data.schemes.map(s => [s.id,s]));
    for (const field of container.querySelectorAll('.region-field')) {
      const buttons = [...field.querySelectorAll('.region-point')], width = field.clientWidth || Math.max(260, (options.width || 1120) / (expanded ? 1 : options.width < 600 ? 1 : options.width < 1000 ? 2 : 3));
      if (!width || !buttons.length) continue;
      const labelled = expanded, visibleButtons = buttons.filter(button => !button.hidden);
      const columns = Math.max(1, Math.floor(width / 245));
      const rowHeight = 54;
      const rows = data.domains.find(d => d.id === field.dataset.domain)?.rows;
      const cluster = labelled ? null : regionGeometry(visibleButtons.map(b => schemes.get(b.dataset.scheme)), width, data.relationships, options.challenges, rows);
      const height = labelled ? Math.ceil(visibleButtons.length / columns) * rowHeight + 12 : cluster.height;
      const visiblePositions = labelled ? visibleButtons.map((_, i) => ({x:14 + (i % columns) * width / columns, y:28 + Math.floor(i / columns) * rowHeight})) : cluster.positions;
      const byScheme = new Map(visibleButtons.map((button,i) => [button.dataset.scheme,visiblePositions[i]]));
      const positions = buttons.map(button => byScheme.get(button.dataset.scheme) || {x:0,y:0});
      field.style.height = `${height}px`;
      field.classList.toggle('all-labels', labelled);
      field.querySelector('.connection-lines')?.remove();
      // Labels must clear the visible marker, not its larger invisible pointer
      // target. The labelled button itself remains one continuous click target.
      const occupied = [], dotRects = positions.map((p, i) => {
        if (buttons[i].hidden) return null;
        const radius = buttons[i].classList.contains('has-challenge') ? 8.5 : 5;
        return {x:p.x-radius,y:p.y-radius,w:radius*2,h:radius*2};
      });
      const overlaps = (a,b) => a.x < b.x+b.w+5 && a.x+a.w+5 > b.x && a.y < b.y+b.h+4 && a.y+a.h+4 > b.y;
      const valid = r => r.x >= 0 && r.y >= 0 && r.x+r.w <= width && r.y+r.h <= height;
      const candidatesFor = (p,w,h) => [13, 21, 29, 37, 53, 69].flatMap(gap => [
        {cls:'', x:p.x+gap,y:p.y-h/2,w,h},
        {cls:'label-left',x:p.x-w-gap,y:p.y-h/2,w,h},
        {cls:'label-above',x:p.x-w/2,y:p.y-h-gap,w,h},
        {cls:'label-below',x:p.x-w/2,y:p.y+gap,w,h},
        {cls:'label-ne',x:p.x+gap,y:p.y-h-gap,w,h},
        {cls:'label-nw',x:p.x-w-gap,y:p.y-h-gap,w,h},
        {cls:'label-se',x:p.x+gap,y:p.y+gap,w,h},
        {cls:'label-sw',x:p.x-w-gap,y:p.y+gap,w,h},
        ...[0, .25, .75, 1].flatMap(fraction => {
          const x = Math.max(0, Math.min(width-w, p.x-w*fraction));
          return [{x,y:p.y-h-gap,w,h}, {x,y:p.y+gap,w,h}];
        })
      ]);
      // Establish dimensions before arranging labels. All appearances use the
      // same node positions, but wider type needs a different wrapping width.
      buttons.forEach((button,i) => {
        const p = positions[i];
        button.style.left = `${p.x}px`; button.style.top = `${p.y}px`;
        button.classList.remove('show-label', 'label-left', 'label-above', 'label-below', 'label-ne', 'label-nw', 'label-se', 'label-sw');
        const label = button.querySelector('.map-label');
        for (const property of ['left','right','top','bottom','transform']) label.style[property] = '';
        const maxWidth = 125;
        const labelWidth = button.classList.contains('has-challenge') ? Math.min(maxWidth, width * .48) : Math.min(165, width * .45);
        label.style.maxWidth = `${labelled ? width / columns - 35 : labelWidth}px`;
      });
      const measureLabels = () => buttons.map((button,i) => {
        const label = button.querySelector('.map-label');
        const candidates = candidatesFor(positions[i], label.offsetWidth, label.offsetHeight);
        if (positions[i].preferLeft) [candidates[0], candidates[1]] = [candidates[1], candidates[0]];
        return {button,i,candidates, options:candidates.filter(r => valid(r) && !dotRects.some((o,j) => o && i !== j && overlaps(r,o)))};
      });
      let labels = measureLabels();
      // Give search matches and available challenges first choice of space. A
      // greedy first choice can otherwise block a later, longer name. Bound
      // the search so a larger future catalogue cannot stall the interface.
      const named = entries => entries.filter(x => !x.button.hidden && (options.query
        ? x.button.classList.contains('is-result') : x.button.classList.contains('has-challenge')))
        .sort((a,b) => a.options.length-b.options.length);
      let anchors = named(labels);
      const choices = new Map();
      let attempts = 0;
      function fitAnchors(index) {
        if (index === anchors.length) return true;
        if (++attempts > 3000) return false;
        const item = anchors[index];
        for (const candidate of item.options) {
          if ([...choices.values()].some(o => overlaps(candidate,o))) continue;
          choices.set(item.i, candidate);
          if (fitAnchors(index + 1)) return true;
          choices.delete(item.i);
        }
        return false;
      }
      if (!labelled && !fitAnchors(0)) {
        // A dense ring can need narrower multi-line names. Prefer wrapping to
        // hiding a search match or covering another scheme's marker.
        for (const item of anchors) {
          const label = item.button.querySelector('.map-label');
          label.style.maxWidth = `${Math.min(parseFloat(label.style.maxWidth), Math.max(96, width * .3))}px`;
        }
        labels = measureLabels(); anchors = named(labels); choices.clear(); attempts = 0;
        fitAnchors(0);
      }
      for (const item of anchors) if (choices.has(item.i)) occupied.push(choices.get(item.i));
      // Then fill the remaining spaces, shortest names first. Never move a
      // marker, shrink its target or cover another name just to fit a label.
      const ordered = [...labels].sort((a,b) => Number(choices.has(b.i))-Number(choices.has(a.i)) ||
        a.button.querySelector('.map-label').offsetWidth-b.button.querySelector('.map-label').offsetWidth);
      for (const {button,i,candidates,options:placements} of ordered) {
        if (labelled) { button.classList.add('show-label'); continue; }
        const fitting = placements.find(r => !occupied.some(o => overlaps(r,o)));
        const chosen = choices.get(i) || fitting || candidates.find(valid) || candidates[0];
        const label = button.querySelector('.map-label'), point = positions[i];
        label.style.left = `${chosen.x-point.x+13}px`; label.style.top = `${chosen.y-point.y+13}px`;
        label.style.right = 'auto'; label.style.bottom = 'auto'; label.style.transform = 'none';
        if (!button.hidden && (options.query ? button.classList.contains('is-result') : choices.has(i) || fitting)) {
          button.classList.add('show-label');
          if (!choices.has(i)) occupied.push(chosen);
        }
      }
      // Expanded categories are a readable list, not a spatial graph. Drawing
      // edges across its rows makes unrelated names look connected.
      if (expanded) continue;
      const svg = document.createElementNS('http://www.w3.org/2000/svg','svg');
      svg.classList.add('connection-lines'); svg.setAttribute('viewBox',`0 0 ${width} ${height}`); svg.setAttribute('aria-hidden','true');
      const coordinates = new Map(buttons.filter(b => !b.hidden).map(b => [b.dataset.scheme, {x:parseFloat(b.style.left),y:parseFloat(b.style.top)}]));
      for (const relation of data.relationships) {
        const from = coordinates.get(relation.from), to = coordinates.get(relation.to); if (!from || !to) continue;
        const path = document.createElementNS('http://www.w3.org/2000/svg','path');
        path.classList.add('connection-line'); path.dataset.from = relation.from; path.dataset.to = relation.to;
        const length = Math.hypot(to.x-from.x, to.y-from.y), ux = (to.x-from.x)/length, uy = (to.y-from.y)/length;
        if (!length) continue;
        const start = options.challenges.has(relation.from) ? 10 : 6, end = options.challenges.has(relation.to) ? 10 : 6;
        path.setAttribute('d',`M${from.x+ux*start},${from.y+uy*start} L${to.x-ux*end},${to.y-uy*end}`); svg.append(path);
      }
      field.prepend(svg);
    }
  }
  function regions(container, entries, options) {
    const data = {schemes:options.schemes, domains:options.domains, families:options.families, relationships:options.relationships};
    const families = new Map(data.families.map(f => [f.id,f])), matches = new Set(entries.map(s => s.id));
    const focused = data.domains.find(d => d.id === options.domain);
    if (focused) {
      const back = el('button','map-back','Whole map'); back.type = 'button';
      back.addEventListener('click',() => options.openRegion(null, focused.id)); container.append(back);
    }
    const board = el('div','region-board'); board.classList.toggle('is-expanded',Boolean(focused));
    board.classList.toggle('has-query',Boolean(options.query)); board.classList.toggle('show-connections',options.connections && !focused);
    board.dataset.width = String(options.width || 1120);
    for (const domain of focused ? [focused] : data.domains) {
      const members = data.schemes.filter(s => families.get(s.family)?.domain === domain.id);
      const visible = members.filter(s => !options.onlyChallenges || options.challenges.has(s.id));
      if (!visible.length) continue;
      const found = visible.filter(s => matches.has(s.id));
      const section = el('section','map-region'); section.dataset.region = domain.id;
      section.setAttribute('aria-labelledby','map-region-'+domain.id);
      section.classList.toggle('no-match',Boolean(options.query) && !found.length);
      const head = el('div','region-heading'), title = el('h2'); title.id = 'map-region-'+domain.id;
      if (focused) { title.textContent = domain.name; title.tabIndex = -1; }
      else {
        const open = el('button','region-heading-button'); open.type = 'button';
        open.append(el('span','',domain.name),el('span','region-open','›'));
        open.setAttribute('aria-label','Explore '+domain.name+', '+visible.length+(visible.length===1?' scheme':' schemes'));
        open.addEventListener('click',() => options.openRegion(domain.id)); title.append(open);
      }
      head.append(title,el('span','region-count',options.query ? found.length+' / '+visible.length : String(visible.length)));
      section.append(head);
      const field = el('div','region-field'); field.dataset.domain = domain.id;
      for (const scheme of members) {
        const names=schemeNames(scheme), labelName=focused ? scheme.name : names.short;
        const button = el('button','region-point'); button.type = 'button'; button.dataset.scheme = scheme.id;
        button.classList.toggle('has-challenge',options.challenges.has(scheme.id));
        button.classList.toggle('is-result',Boolean(options.query) && matches.has(scheme.id));
        button.classList.toggle('not-result',Boolean(options.query) && !matches.has(scheme.id));
        button.hidden = options.onlyChallenges && !options.challenges.has(scheme.id);
        const accessibleName=names.full===labelName ? names.full : labelName+' — '+names.full;
        button.setAttribute('aria-label',accessibleName+(options.challenges.has(scheme.id) ? ', challenge available' : '')+'. Scheme details');
        button.setAttribute('aria-haspopup','dialog'); button.setAttribute('aria-pressed',String(options.selected === scheme.id));
        const marker = el('span','region-marker'), label = el('span','map-label',labelName);
        marker.setAttribute('aria-hidden','true'); label.setAttribute('aria-hidden','true');
        button.append(marker,label);
        if(names.full!==labelName)attachFullName(button,names.full);
        button.addEventListener('click',() => options.select(scheme.id)); field.append(button);
      }
      section.append(field); board.append(section);
    }
    board.dataset.regions = String(board.children.length);
    container.append(board); positionRegions(container,data,options);
  }
  function render(view,container,entries,options){({table,branches,network,regions})[view](container,entries,options);}
  return {descriptions,render,treeGeometry,networkGeometry,regionGeometry,schemeNames,dismissFullNames};
});
