"""Inventory and visualize every recorded office dataset without summing overlaps."""
from collections import Counter
from datetime import date
from django.core.exceptions import ValidationError
from django.db.models import Q, Count
from .analytics_service import grouped, bars
from .models import NursingAnalyticsSnapshot, NursingLifecycleFact, NursingPractitionerIndex, RegistryArchiveRecord
from apps.workforce.models import NursingScreeningCase, Facility, TrainingInstitution
from .atp_gender_report import gender_label


def filter_recorded_stage(qs, name, filters):
    fields={'operational':'record_type','lifecycle':'lifecycle_stage','archive':'archive_status','review':'status','screening':'review_status'}
    if filters.get('recorded_layer')==name and filters.get('recorded_stage'):
        qs=qs.filter(**{fields[name]:filters['recorded_stage']})
    return qs


def layer(qs, *, year=None, gender=None, dob=None, stage=None, cadre=None, province=None, institution=None, facility=None, nationality=None, age=None, as_of=None):
    total = qs.count()
    genders = Counter(); ages = Counter()
    if gender:
        for row in qs.order_by().values(gender).annotate(n=Count('pk')): genders[gender_label(row[gender])] += row['n']
    if dob or age:
        fields = [field for field in [dob, age] if field]
        for row in qs.values(*fields).iterator():
            birth = row.get(dob) if dob else None
            number = (as_of.year-birth.year-((as_of.month,as_of.day)<(birth.month,birth.day))) if birth and birth<=as_of else (row.get(age) if age else None)
            band = 'Age not captured' if number is None or number < 0 else 'Under 25' if number < 25 else '25-34' if number < 35 else '35-44' if number < 45 else '45-54' if number < 55 else '55-64' if number < 65 else '65+'
            ages[band] += 1
    output = {'total':total, 'gender':bars(genders), 'age':bars(ages)}
    for key, field in [('years',year),('stages',stage),('cadres',cadre),('provinces',province),('institutions',institution),('facilities',facility),('nationalities',nationality)]:
        output[key] = grouped(qs,field) if field else []
    output['years'] = sorted(output['years'],key=lambda r:(r.get('filter_value') in [None,''],str(r.get('filter_value'))))
    output['coverage'] = {'gender_captured':sum(n for label,n in genders.items() if label in {'Female','Male'}),
                          'age_captured':sum(n for label,n in ages.items() if label!='Age not captured')}
    return output


def scoped_recorded_sets(scope, filters, records, source):
    archives = RegistryArchiveRecord.objects.filter(scope=scope)
    facts = NursingLifecycleFact.objects.none()
    screening = NursingScreeningCase.objects.none()
    selected = None
    versions = []
    index = NursingPractitionerIndex.objects.none()
    if scope == 'nursing':
        snapshots = NursingAnalyticsSnapshot.objects.order_by('-is_active','-created_at','-pk')
        versions = list(snapshots.values('id','is_active','source_file_name','created_at','imported_rows'))
        for version in versions: version['created_at']=version['created_at'].isoformat()
        requested = filters.get('lifecycle_snapshot','latest')
        selected = snapshots.first() if requested=='latest' else snapshots.filter(pk=int(requested)).first() if requested!='all' else None
        if requested not in {'latest','all'} and not selected: raise ValidationError('Unknown Nursing Council lifecycle snapshot.')
        facts = NursingLifecycleFact.objects.all()
        index = NursingPractitionerIndex.objects.all()
        if requested!='all':
            facts = facts.filter(snapshot=selected) if selected else facts.none()
            index = index.filter(snapshot=selected) if selected else index.none()
        screening = NursingScreeningCase.objects.all()
    for key, value in filters.items():
        if not value: continue
        if key=='year':
            facts=facts.filter(cycle_year=int(value)); archives=archives.filter(record_year=int(value)); screening=screening.filter(cycle_date__year=int(value))
            index=index.filter(first_year__lte=int(value),latest_year__gte=int(value))
        elif key in {'province','cadre'}:
            actual='' if value=='__missing__' else value
            facts=facts.filter(**{key:actual}); archives=archives.filter(**{key:actual})
            index=index.filter(**{'latest_'+key:actual})
            screening=screening.filter(province=actual) if key=='province' else screening.none()
        elif key in {'facility','institution'}:
            model=Facility if key=='facility' else TrainingInstitution
            name=model.objects.filter(pk=value).values_list('name',flat=True).first() or '__missing_reference__'
            facts=facts.filter(**{key:name}); archives=archives.filter(facility=name) if key=='facility' else archives.none()
            screening=screening.filter(**{('employer_address' if key=='facility' else 'institution'):name})
            index=index.filter(latest_facility=name) if key=='facility' else index.none()
        elif key=='authority_type':
            facts=facts.none();archives=archives.none();screening=screening.none();index=index.none()
    return facts, archives, screening, index, selected, versions


def build_recorded(scope, filters, records, source):
    as_of=date.fromisoformat(filters['as_of'])
    facts,archives,screening,index,selected,versions=scoped_recorded_sets(scope,filters,records,source)
    stage_options={'operational':grouped(records,'record_type'),'review':grouped(source,'status'),'archive':grouped(archives,'archive_status')}
    if scope=='nursing': stage_options.update(lifecycle=grouped(facts,'lifecycle_stage'),screening=grouped(screening,'review_status'))
    records=filter_recorded_stage(records,'operational',filters);source=filter_recorded_stage(source,'review',filters)
    facts=filter_recorded_stage(facts,'lifecycle',filters);archives=filter_recorded_stage(archives,'archive',filters);screening=filter_recorded_stage(screening,'screening',filters)
    layers={'operational':layer(records,year='record_year',gender='gender',dob='date_of_birth',stage='record_type',cadre='category',province='province',institution='institution_name',facility='workplace_address',nationality='nationality',as_of=as_of),
            'archive':layer(archives,year='record_year',stage='archive_status',cadre='cadre',province='province',facility='facility',age='age',as_of=as_of),
            'review':layer(source,year='source_year' if scope=='medical' else 'cycle_year',stage='status',cadre='category' if scope=='medical' else 'cadre',gender='gender' if scope=='medical' else None,dob='date_of_birth' if scope=='medical' else None,as_of=as_of)}
    if scope=='nursing':
        layers['lifecycle']=layer(facts,year='cycle_year',gender='sex',dob='dob',age='age',stage='lifecycle_stage',cadre='cadre',province='province',institution='institution',facility='facility',nationality='nationality_group',as_of=as_of)
        layers['screening']=layer(screening,year='graduation_year',gender='sex',dob='date_of_birth',stage='review_status',province='province',institution='institution',facility='employer_address',nationality='country',as_of=as_of)
    if any(filters.get(k) for k in ['province','facility','institution','authority_type']): layers['review']['total']=None
    stages=dict(records.order_by().values_list('record_type').annotate(n=Count('pk')))
    metrics={'operational_rows':layers['operational']['total'],'imported_atp_rows':stages.get('practicing_license',0),
             'imported_provisional_rows':stages.get('provisional',0),'imported_full_rows':sum(stages.get(k,0) for k in ['full','full_approved']),
             'archived_rows':layers['archive']['total'],'lifecycle_rows':layers.get('lifecycle',{}).get('total'),
             'screening_rows':layers.get('screening',{}).get('total'),'import_identity_groups':index.count() if scope=='nursing' else None}
    lifecycle_stages={row.get('filter_value'):row['value'] for row in layers.get('lifecycle',{}).get('stages',[])}
    metrics.update(lifecycle_atp_rows=lifecycle_stages.get('Authority to Practice',0),lifecycle_provisional_rows=lifecycle_stages.get('Provisional Licence',0),lifecycle_full_rows=lifecycle_stages.get('Full Licence',0))
    catalog=[{'label':'Operational / historical imported records','value':metrics['operational_rows'],'dataset':'activity','note':'All record types; repeat years and people can occur.'},
             {'label':'Source-review queue observations','value':layers['review']['total'],'dataset':'sources','note':'Queue records overlap with source/import records; this is not the full import inventory.'},
             {'label':'Archived / held registry records','value':metrics['archived_rows'],'dataset':'archive','note':'Archive references can point to records already represented elsewhere.'}]
    if scope=='nursing':
        catalog += [{'label':'Lifecycle workbook observations (selected version)','value':metrics['lifecycle_rows'],'dataset':'lifecycle','note':'Default: latest active snapshot. Includes quality-held observations.'},
                    {'label':'Full-licence screening records','value':metrics['screening_rows'],'dataset':'screening','note':'Screening evidence is separate from issued licences.'},
                    {'label':'Imported identity groups (selected version)','value':metrics['import_identity_groups'],'dataset':'index','note':'Source-derived groups, not independently verified unique people.'}]
    return {'metrics':metrics,'catalog':catalog,'layers':layers,'versions':versions,'stage_options':stage_options,
            'selected_snapshot':{'id':selected.pk,'name':selected.source_file_name} if selected else None,
            'all_versions':filters.get('lifecycle_snapshot')=='all',
            'notes':['These datasets overlap. Do not add their row totals to estimate people.',
                     'A recorded stage/type selection filters only its selected dataset in this section; other inventories remain separate.',
                     'The review queue is a small subset of recorded sources, not the total imported database.',
                     'Lifecycle versions are retained separately; selecting all versions counts the same observations again when workbooks were reimported.',
                     'All recorded-data charts include unverified, held and historical records in their own datasets; they do not imply current practice authority.',
                     'Age is derived from recorded birth date where available; lifecycle age values are source-reported fallbacks. Historical rows can repeat a person at different ages.']}
