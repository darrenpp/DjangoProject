"""Refresh legacy grouped panels after a reviewed lifecycle field correction."""
from collections import defaultdict
from django.db import transaction
from django.db.models import Count
from .models import (NursingAnalyticsSnapshot,NursingLifecycleFact,NursingStageYearMetric,NursingCadreStageMetric,NursingFacilityCadreYearMetric,NursingInstitutionCadreYearMetric,NursingProvinceYearMetric)


@transaction.atomic
def rebuild_snapshot_summaries(pk):
    snapshot=NursingAnalyticsSnapshot.objects.select_for_update().get(pk=pk)
    facts=NursingLifecycleFact.objects.filter(snapshot=snapshot)
    stage_fields={'Provisional Licence':'provisional_licence_count','Full Licence':'full_licence_count','Authority to Practice':'authority_to_practice_count'}
    for model,fieldnames in [(NursingStageYearMetric,['cycle_year']),(NursingCadreStageMetric,['cadre','cadre_group'])]:
        groups=defaultdict(lambda:defaultdict(int))
        for row in facts.values(*fieldnames,'lifecycle_stage').annotate(n=Count('pk')):
            k=tuple(row[f] for f in fieldnames);groups[k]['grand_total']+=row['n']
            if row['lifecycle_stage'] in stage_fields:groups[k][stage_fields[row['lifecycle_stage']]]+=row['n']
        model.objects.filter(snapshot=snapshot).delete();objects=[]
        for key,counts in groups.items():
            fields=dict(zip(fieldnames,key))
            if 'cycle_year' in fields:
                fields['year']=fields.pop('cycle_year');fields['year_label']=str(fields['year'] or 'Unknown')
            objects.append(model(snapshot=snapshot,**fields,**counts))
        model.objects.bulk_create(objects,batch_size=500)
    mappings=[(NursingFacilityCadreYearMetric,['facility','province','organization_type','cadre','cycle_year']),
              (NursingInstitutionCadreYearMetric,['institution','lifecycle_stage','cadre','cycle_year']),
              (NursingProvinceYearMetric,['province','cycle_year'])]
    for model,fields in mappings:
        rows=facts.filter(lifecycle_stage='Authority to Practice') if model==NursingProvinceYearMetric else facts
        grouped=rows.order_by().values(*fields).annotate(n=Count('pk'));objects=[]
        for row in grouped:
            count=row.pop('n');year=row.pop('cycle_year')
            objects.append(model(snapshot=snapshot,year=year,year_label=str(year or 'Unknown'),count=count,**row))
        model.objects.filter(snapshot=snapshot).delete();model.objects.bulk_create(objects,batch_size=500)
    from .nursing_analytics_import import build_filter_options
    snapshot.filter_options=build_filter_options(snapshot)
    snapshot.save(update_fields=['filter_options'])
