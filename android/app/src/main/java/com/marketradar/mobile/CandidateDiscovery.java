package com.marketradar.mobile;

import java.util.HashSet;
import java.util.Set;

/** Candidate discovery uses the same query-derived evidence for every item. */
final class CandidateDiscovery {
    private CandidateDiscovery(){}

    static boolean shouldInspect(String query,String title,
                                 String context,String imageAlt){
        String q=ScanEngine.norm(query);
        String evidence=ScanEngine.norm(title+" "+imageAlt+" "+context);
        if(q.isBlank()||evidence.isBlank())return false;
        if(ScanEngine.exact(query,title) ||
           ScanEngine.exact(query,imageAlt) ||
           ScanEngine.exact(query,context))return true;
        Set<String> words=new HashSet<>(java.util.Arrays.asList(evidence.split(" ")));
        Set<String> queryWords=new HashSet<>(java.util.Arrays.asList(q.split(" ")));
        int matched=0,significant=0;
        for(String term:queryWords){
            if(term.length()<3&&!term.matches(".*[0-9].*"))continue;
            significant++;
            if(words.contains(term))matched++;
        }
        // Overlap is a discovery hint only. The identity gate must still
        // validate the sold object and all explicitly requested constraints.
        return significant>0 && matched>0 && matched*2>=significant;
    }
}
